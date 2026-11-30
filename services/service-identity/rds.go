package identity

// Minimal IRSA-only RDS IAM adapter. No CLI, static keys, IMDS, credential process
// or configurable HTTP endpoint. Tokens are regenerated for each physical login.
import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"crypto/tls"
	"encoding/hex"
	"encoding/xml"
	"errors"
	"io"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
)

var errIAM = errors.New("RDS IAM identity or verified TLS unavailable")
var regionName = regexp.MustCompile(`^[a-z]{2}(?:-[a-z]+)+-[0-9]+$`)
var roleName = regexp.MustCompile(`^arn:aws:iam::[0-9]{12}:role/[A-Za-z0-9+=,.@_/-]+$`)
var dbName = regexp.MustCompile(`^cf_(project|infrastructure|deployment|aiops|migrator|finops_project|finops_audit|drift|inference)$`)

type iamCredentials struct {
	AccessKey string    `xml:"AccessKeyId"`
	Secret    string    `xml:"SecretAccessKey"`
	Token     string    `xml:"SessionToken"`
	Expiry    time.Time `xml:"Expiration"`
}

type irsaProvider struct {
	mu                 sync.Mutex
	credentials        iamCredentials
	region, role, file string
	client             *http.Client
	now                func() time.Time
}

func (p *irsaProvider) retrieve(ctx context.Context) (iamCredentials, error) {
	p.mu.Lock()
	defer p.mu.Unlock()
	now := p.now().UTC()
	if now.Add(5 * time.Minute).Before(p.credentials.Expiry) {
		return p.credentials, nil
	}
	// The projected file rotates; read it again at EVERY credential refresh.
	file, err := os.Open(p.file)
	if err != nil {
		return iamCredentials{}, errIAM
	}
	raw, err := io.ReadAll(io.LimitReader(file, 1024*1024+1))
	file.Close()
	if err != nil || len(raw) == 0 || len(raw) > 1024*1024 {
		return iamCredentials{}, errIAM
	}
	form := url.Values{"Action": {"AssumeRoleWithWebIdentity"}, "Version": {"2011-06-15"},
		"RoleArn": {p.role}, "RoleSessionName": {"cloudforge-rds"}, "DurationSeconds": {"900"},
		"WebIdentityToken": {strings.TrimSpace(string(raw))}}
	request, err := http.NewRequestWithContext(ctx, "POST", "https://sts."+p.region+".amazonaws.com/", strings.NewReader(form.Encode()))
	if err != nil {
		return iamCredentials{}, errIAM
	}
	request.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	response, err := p.client.Do(request)
	if err != nil {
		return iamCredentials{}, errIAM
	}
	defer response.Body.Close()
	data, err := io.ReadAll(io.LimitReader(response.Body, 65537))
	if err != nil || len(data) > 65536 || response.StatusCode != 200 {
		return iamCredentials{}, errIAM
	}
	var result struct {
		Credentials iamCredentials `xml:"AssumeRoleWithWebIdentityResult>Credentials"`
	}
	if xml.Unmarshal(data, &result) != nil || result.Credentials.AccessKey == "" || result.Credentials.Secret == "" || result.Credentials.Token == "" ||
		!result.Credentials.Expiry.After(now.Add(5*time.Minute)) || result.Credentials.Expiry.After(now.Add(time.Hour)) {
		return iamCredentials{}, errIAM
	}
	p.credentials = result.Credentials
	return p.credentials, nil
}

func hmacSHA(key []byte, value string) []byte {
	h := hmac.New(sha256.New, key)
	h.Write([]byte(value))
	return h.Sum(nil)
}
func hashSHA(value string) string { h := sha256.Sum256([]byte(value)); return hex.EncodeToString(h[:]) }

// rdsToken follows SigV4 query authentication (rds-db, host signed header,
// 900 second expiry). It performs no network I/O. Credentials are never logged.
func rdsToken(host string, port uint16, user, region string, credentials iamCredentials, now time.Time) string {
	date := now.UTC().Format("20060102")
	stamp := now.UTC().Format("20060102T150405Z")
	scope := date + "/" + region + "/rds-db/aws4_request"
	authority := host + ":" + strconv.Itoa(int(port))
	query := url.Values{"Action": {"connect"}, "DBUser": {user}, "X-Amz-Algorithm": {"AWS4-HMAC-SHA256"},
		"X-Amz-Credential": {credentials.AccessKey + "/" + scope}, "X-Amz-Date": {stamp}, "X-Amz-Expires": {"900"},
		"X-Amz-SignedHeaders": {"host"}, "X-Amz-Security-Token": {credentials.Token}}
	encoded := strings.ReplaceAll(query.Encode(), "+", "%20")
	canonical := "GET\n/\n" + encoded + "\nhost:" + authority + "\n\nhost\n" + hashSHA("")
	key := hmacSHA([]byte("AWS4"+credentials.Secret), date)
	key = hmacSHA(key, region)
	key = hmacSHA(key, "rds-db")
	key = hmacSHA(key, "aws4_request")
	signature := hex.EncodeToString(hmacSHA(key, "AWS4-HMAC-SHA256\n"+stamp+"\n"+scope+"\n"+hashSHA(canonical)))
	return authority + "/?" + encoded + "&X-Amz-Signature=" + signature
}

// DatabaseBeforeConnect returns a pgxpool hook, so reconnects never reuse the
// token from initial process startup. Established sessions do not expire at 15m.
func DatabaseBeforeConnect(config *pgx.ConnConfig) (func(context.Context, *pgx.ConnConfig) error, error) {
	if err := ValidateOutboundProxy(); err != nil {
		return nil, err
	}
	mode := os.Getenv("DATABASE_AUTH_MODE")
	if mode == "" || mode == "password" {
		return nil, nil
	}
	if mode != "iam" {
		return nil, errIAM
	}
	region := os.Getenv("AWS_REGION")
	role := os.Getenv("AWS_ROLE_ARN")
	file := os.Getenv("AWS_WEB_IDENTITY_TOKEN_FILE")
	if !regionName.MatchString(region) || !roleName.MatchString(role) ||
		(file != "/var/run/secrets/eks.amazonaws.com/serviceaccount/token" && file != "/var/run/aws-identity/token") ||
		os.Getenv("AWS_ACCESS_KEY_ID") != "" || os.Getenv("AWS_SECRET_ACCESS_KEY") != "" || os.Getenv("AWS_PROFILE") != "" || os.Getenv("AWS_SESSION_TOKEN") != "" {
		return nil, errIAM
	}
	if !validIAMDatabase(config, region) {
		return nil, errIAM
	}
	if config.ConnectTimeout <= 0 || config.ConnectTimeout > 5*time.Second {
		config.ConnectTimeout = 5 * time.Second
	}
	provider := &irsaProvider{region: region, role: role, file: file, now: time.Now,
		client: &http.Client{Timeout: 3 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}
	host, port, user := config.Host, config.Port, config.User
	return func(ctx context.Context, conn *pgx.ConnConfig) error {
		if !validIAMDatabase(conn, region) || conn.Host != host || conn.Port != port || conn.User != user {
			return errIAM
		}
		credentials, err := provider.retrieve(ctx)
		if err != nil {
			return errIAM
		}
		if conn.TLSConfig.MinVersion < tls.VersionTLS12 {
			conn.TLSConfig.MinVersion = tls.VersionTLS12
		}
		conn.Password = rdsToken(host, port, user, region, credentials, provider.now())
		return nil
	}, nil
}

func validIAMDatabase(config *pgx.ConnConfig, region string) bool {
	return config != nil && dbName.MatchString(config.User) && config.Password == "" &&
		regexp.MustCompile(`^[a-z0-9][a-z0-9.-]*\.`+regexp.QuoteMeta(region)+`\.rds\.amazonaws\.com$`).MatchString(config.Host) &&
		config.Port == 5432 && len(config.Fallbacks) == 0 && config.TLSConfig != nil &&
		!config.TLSConfig.InsecureSkipVerify && config.TLSConfig.ServerName == config.Host && config.TLSConfig.RootCAs != nil
}

// DatabaseMaxConns permits only a reduction of the reviewed ten-connection ceiling.
func DatabaseMaxConns() (int32, error) {
	value := os.Getenv("DATABASE_MAX_CONNS")
	if value == "" {
		return 10, nil
	}
	maximum, err := strconv.Atoi(value)
	if err != nil || maximum < 2 || maximum > 10 {
		return 0, errors.New("database pool bound must be between two and ten")
	}
	return int32(maximum), nil
}

// ValidateOutboundProxy never accepts cleartext or arbitrary proxy destinations.
func ValidateOutboundProxy() error {
	if os.Getenv("CLOUDFORGE_DEPLOYMENT_PROFILE") != "portfolio" {
		return nil
	}
	parsed, err := url.Parse(os.Getenv("HTTPS_PROXY"))
	principal := os.Getenv("CLOUDFORGE_PROXY_PRINCIPAL")
	if err != nil || parsed.User == nil {
		return errors.New("approved authenticated HTTPS egress proxy required")
	}
	password, _ := parsed.User.Password()
	if parsed.Scheme != "https" || parsed.Host != "cloudforge-egress.cloudforge.svc.cluster.local:8443" || parsed.Path != "" || parsed.RawQuery != "" || parsed.Fragment != "" ||
		(principal != "infrastructure-service" && principal != "drift") || parsed.User.Username() != principal || len(password) < 32 || os.Getenv("AWS_CA_BUNDLE") == "" {
		return errors.New("approved authenticated HTTPS egress proxy required")
	}
	return nil
}
