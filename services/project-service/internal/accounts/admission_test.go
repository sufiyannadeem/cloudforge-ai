package accounts

import (
	"context"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	identity "github.com/sufiyannadeem/cloudforge-service-identity"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

type admissionDB struct {
	accountDatabase
	tx  *admissionTx
	err error
}

func (d admissionDB) Begin(context.Context) (pgx.Tx, error) { return d.tx, d.err }

type admissionTx struct {
	pgx.Tx
	values    []bool
	committed bool
	failure   error
	calls     int
}

func (t *admissionTx) Exec(context.Context, string, ...any) (pgconn.CommandTag, error) {
	return pgconn.CommandTag{}, t.failure
}
func (t *admissionTx) QueryRow(context.Context, string, ...any) pgx.Row {
	t.calls++
	return admissionRow{t.values[t.calls-1]}
}
func (t *admissionTx) Commit(context.Context) error   { t.committed = true; return t.failure }
func (t *admissionTx) Rollback(context.Context) error { return nil }

type admissionRow struct{ allowed bool }

func (r admissionRow) Scan(dest ...any) error { *(dest[0].(*bool)) = r.allowed; return nil }
func TestAdmissionCommitsDeniedAndAdmittedCounters(t *testing.T) {
	for _, values := range [][]bool{{false}, {true, false}, {true, true}} {
		tx := &admissionTx{values: values}
		store := &Store{db: admissionDB{tx: tx}}
		err := store.AdmitLogin(context.Background(), 17)
		want := values[len(values)-1]
		if (err == nil) != want || !tx.committed || tx.calls != len(values) {
			t.Fatal("admission not committed or global denial bypassed")
		}
	}
}
func TestAdmissionFailsClosed(t *testing.T) {
	for _, bucket := range []int{-1, 0, 4097} {
		if !errors.Is((&Store{}).AdmitLogin(context.Background(), bucket), ErrBusy) {
			t.Fatal("invalid bucket admitted")
		}
	}
	store := &Store{db: admissionDB{err: errors.New("database unavailable")}}
	if store.AdmitLogin(context.Background(), 1) == nil {
		t.Fatal("outage admitted")
	}
	tx := &admissionTx{failure: errors.New("lock unavailable")}
	store.db = admissionDB{tx: tx}
	if store.AdmitLogin(context.Background(), 1) == nil || tx.committed {
		t.Fatal("failed transaction admitted")
	}
}

type deniedSessions struct{ testSessions }

func (deniedSessions) AdmitLogin(context.Context, int) error { return ErrBusy }
func (deniedSessions) Login(context.Context, string, string) (Identity, string, error) {
	panic("password hashing must not be reached")
}
func TestHTTPAdmissionDeniesBeforeLogin(t *testing.T) {
	mux := http.NewServeMux()
	key := strings.Repeat("test", 10)
	RegisterRoutes(mux, deniedSessions{}, key)
	r := httptest.NewRequest("POST", "/internal/auth/login", strings.NewReader(`{"username":"unknown","password":"synthetic","clientBucket":1}`))
	now := time.Now().Unix()
	r.Header.Set(identity.Header, identity.Sign(identity.Claims{Issuer: "frontend", Audience: "project", Method: r.Method, Target: r.URL.RequestURI(), Issued: now, Expiry: now + 25, Nonce: strings.Repeat("a", 32)}, key))
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, r)
	if w.Code != http.StatusTooManyRequests {
		t.Fatalf("admission status=%d", w.Code)
	}
}
