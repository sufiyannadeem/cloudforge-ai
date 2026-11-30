//go:build integration

package accounts

import (
	"context"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// Opt-in real PostgreSQL regression. No fallback to an in-memory success result.
func TestReplicaSafeLoginAdmission(t *testing.T) {
	dsn := os.Getenv("DATABASE_URL")
	if dsn == "" {
		t.Skip("DATABASE_URL required for real PostgreSQL")
	}
	ctx, cancel := context.WithTimeout(t.Context(), 30*time.Second)
	defer cancel()
	admin, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer admin.Close()
	name := "admission_" + strings.ReplaceAll(uuid.NewString(), "-", "")
	schema := pgx.Identifier{name}.Sanitize()
	if _, err = admin.Exec(ctx, "CREATE SCHEMA "+schema); err != nil {
		t.Fatal(err)
	}
	defer admin.Exec(context.Background(), "DROP SCHEMA "+schema+" CASCADE")
	config, err := pgxpool.ParseConfig(dsn)
	if err != nil {
		t.Fatal(err)
	}
	config.ConnConfig.RuntimeParams["search_path"] = name
	db, err := pgxpool.NewWithConfig(ctx, config)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	sql, err := os.ReadFile("../migration/migrations/007_login_admission.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec(ctx, string(sql)); err != nil {
		t.Fatal(err)
	}
	replicas := []*Store{NewStore(db), NewStore(db)}
	run := func(n int, same bool) int32 {
		var count atomic.Int32
		var wg sync.WaitGroup
		for i := 0; i < n; i++ {
			wg.Add(1)
			go func(i int) {
				defer wg.Done()
				bucket := i + 1
				if same {
					bucket = 1
				}
				if replicas[i%2].AdmitLogin(ctx, bucket) == nil {
					count.Add(1)
				}
			}(i)
		}
		wg.Wait()
		return count.Load()
	}
	if got := run(20, true); got != 10 {
		t.Fatalf("client admission=%d want10", got)
	}
	if _, err = db.Exec(ctx, "TRUNCATE auth_login_admission"); err != nil {
		t.Fatal(err)
	}
	if got := run(90, false); got != 60 {
		t.Fatalf("global admission=%d want60", got)
	}
	var count int
	if err = db.QueryRow(ctx, "SELECT count(*) FROM auth_login_admission").Scan(&count); err != nil || count > 4097 {
		t.Fatal("unbounded storage", err)
	}
}
