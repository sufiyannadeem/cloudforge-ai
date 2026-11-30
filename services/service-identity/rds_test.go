package identity

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
)

type roundTrip func(*http.Request) (*http.Response, error)

func (f roundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestRDSTokenMatchesCachedBotocoreGolden(t *testing.T) {
	creds := iamCredentials{AccessKey: strings.Repeat("K", 20), Secret: strings.Repeat("s", 32), Token: "session /+=value"}
	now := time.Date(2026, 11, 25, 12, 0, 0, 0, time.UTC)
	token := rdsToken("database.example.eu-west-1.rds.amazonaws.com", 5432, "cf_project", "eu-west-1", creds, now)
	// Generated independently with cached boto3/botocore, fixed time, no AWS I/O.
	parsed, _ := url.Parse("https://" + token)
	if parsed.Query().Get("X-Amz-Signature") != "36aa87877640dbad5cc4900851e3d4d688d70cff1339fae01be9fb221a539d7f" {
		t.Fatal("SigV4 differs from SDK oracle")
	}
	if token == rdsToken("database.example.eu-west-1.rds.amazonaws.com", 5432, "cf_project", "eu-west-1", creds, now.Add(16*time.Minute)) {
		t.Fatal("Expired login token reused")
	}
}

func TestIRSARefreshReadsRotatedTokenAndRejectsFailure(t *testing.T) {
	now := time.Date(2026, 11, 25, 12, 0, 0, 0, time.UTC)
	file := t.TempDir() + "/projected"
	os.WriteFile(file, []byte("first-fixture"), 0600)
	calls := 0
	fail := false
	provider := &irsaProvider{region: "eu-west-1", role: "arn:aws:iam::123456789012:role/fixture", file: file, now: func() time.Time { return now }}
	provider.client = &http.Client{Transport: roundTrip(func(r *http.Request) (*http.Response, error) {
		calls++
		raw, _ := io.ReadAll(r.Body)
		form, _ := url.ParseQuery(string(raw))
		expected := "first-fixture"
		if calls > 1 {
			expected = "rotated-fixture"
		}
		if r.URL.String() != "https://sts.eu-west-1.amazonaws.com/" || form.Get("WebIdentityToken") != expected || form.Get("DurationSeconds") != "900" {
			t.Fatal("IRSA endpoint/rotation changed")
		}
		if fail {
			return &http.Response{StatusCode: 403, Body: io.NopCloser(strings.NewReader("sensitive denial"))}, nil
		}
		body := fmt.Sprintf(`<AssumeRoleWithWebIdentityResponse><AssumeRoleWithWebIdentityResult><Credentials><AccessKeyId>fixture</AccessKeyId><SecretAccessKey>fixture</SecretAccessKey><SessionToken>fixture</SessionToken><Expiration>%s</Expiration></Credentials></AssumeRoleWithWebIdentityResult></AssumeRoleWithWebIdentityResponse>`, now.Add(15*time.Minute).Format(time.RFC3339))
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(body))}, nil
	})}
	if _, err := provider.retrieve(context.Background()); err != nil {
		t.Fatal(err)
	}
	provider.retrieve(context.Background())
	if calls != 1 {
		t.Fatal("Credential cache not reused")
	}
	os.WriteFile(file, []byte("rotated-fixture"), 0600)
	now = now.Add(11 * time.Minute)
	if _, err := provider.retrieve(context.Background()); err != nil || calls != 2 {
		t.Fatal("Rotated credential refresh failed")
	}
	now = now.Add(11 * time.Minute)
	fail = true
	if _, err := provider.retrieve(context.Background()); err != errIAM {
		t.Fatal("Stale credential fallback allowed")
	}
}

func TestIAMPoolConfigurationFailsClosed(t *testing.T) {
	t.Setenv("DATABASE_AUTH_MODE", "iam")
	t.Setenv("AWS_REGION", "eu-west-1")
	t.Setenv("AWS_ROLE_ARN", "arn:aws:iam::123456789012:role/fixture")
	t.Setenv("AWS_WEB_IDENTITY_TOKEN_FILE", "/var/run/secrets/eks.amazonaws.com/serviceaccount/token")
	for _, key := range []string{"AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE"} {
		t.Setenv(key, "")
	}
	host := "db.fixture.eu-west-1.rds.amazonaws.com"
	config := &pgx.ConnConfig{}
	config.Host = host
	config.Port = 5432
	config.User = "cf_project"
	config.TLSConfig = &tls.Config{ServerName: host, RootCAs: x509.NewCertPool(), MinVersion: tls.VersionTLS12}
	if hook, err := DatabaseBeforeConnect(config); err != nil || hook == nil {
		t.Fatal("Valid IAM pool configuration rejected")
	}
	if config.ConnectTimeout != 5*time.Second {
		t.Fatal("IAM connection timeout is unbounded")
	}
	for _, mutate := range []func(*pgx.ConnConfig){func(c *pgx.ConnConfig) { c.Password = "fixture" }, func(c *pgx.ConnConfig) { c.Host = "alias.invalid" }, func(c *pgx.ConnConfig) { c.TLSConfig.InsecureSkipVerify = true }, func(c *pgx.ConnConfig) { c.TLSConfig.RootCAs = nil }, func(c *pgx.ConnConfig) { c.User = "postgres" }} {
		copy := config.Copy()
		mutate(copy)
		if _, err := DatabaseBeforeConnect(copy); err == nil {
			t.Fatal("Unsafe IAM configuration accepted")
		}
	}
	t.Setenv("AWS_ACCESS_KEY_ID", "fixture")
	if _, err := DatabaseBeforeConnect(config); err == nil {
		t.Fatal("Static credentials accepted")
	}
	t.Setenv("DATABASE_AUTH_MODE", "unknown")
	if _, err := DatabaseBeforeConnect(config); err == nil {
		t.Fatal("Unknown auth mode accepted")
	}
}

func TestPortfolioPoolAndProxyBounds(t *testing.T) {
	t.Setenv("DATABASE_MAX_CONNS", "")
	if n, e := DatabaseMaxConns(); e != nil || n != 10 {
		t.Fatal(n, e)
	}
	for _, v := range []string{"1", "11", "invalid"} {
		t.Setenv("DATABASE_MAX_CONNS", v)
		if _, e := DatabaseMaxConns(); e == nil {
			t.Fatal("accepted pool", v)
		}
	}
	t.Setenv("DATABASE_MAX_CONNS", "2")
	if n, e := DatabaseMaxConns(); e != nil || n != 2 {
		t.Fatal(n, e)
	}
	t.Setenv("CLOUDFORGE_DEPLOYMENT_PROFILE", "portfolio")
	t.Setenv("CLOUDFORGE_PROXY_PRINCIPAL", "drift")
	t.Setenv("AWS_CA_BUNDLE", "/fixture/ca")
	good := "https://drift:" + strings.Repeat("x", 32) + "@cloudforge-egress.cloudforge.svc.cluster.local:8443"
	t.Setenv("HTTPS_PROXY", good)
	if e := ValidateOutboundProxy(); e != nil {
		t.Fatal(e)
	}
	for _, v := range []string{"", strings.Replace(good, "https:", "http:", 1), strings.Replace(good, "cloudforge-egress", "attacker", 1), good + "/path", strings.Replace(good, "drift:", "other:", 1)} {
		t.Setenv("HTTPS_PROXY", v)
		if e := ValidateOutboundProxy(); e == nil {
			t.Fatal("accepted proxy")
		}
	}
}
