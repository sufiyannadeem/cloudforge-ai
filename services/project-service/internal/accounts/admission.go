package accounts

import (
	"context"
	"fmt"
	"time"
)

// AdmitLogin commits before password verification: unknown users and failures count.
// The singleton serializes counters across replicas; neither storage nor admitted
// hashing work can grow with attacker-controlled forwarded addresses.
func (s *Store) AdmitLogin(ctx context.Context, bucket int) error {
	if bucket < 1 || bucket > 4096 {
		return ErrBusy
	}
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	tx, err := s.db.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if _, err = tx.Exec(ctx, `INSERT INTO auth_login_admission(bucket,attempts,reset_at)
        VALUES(0,0,clock_timestamp()+interval '1 minute') ON CONFLICT DO NOTHING`); err != nil {
		return err
	}
	var admitted bool
	// Separate statement after the lock: READ COMMITTED sees the previous commit.
	if _, err = tx.Exec(ctx, `SELECT bucket FROM auth_login_admission WHERE bucket=0 FOR UPDATE`); err != nil {
		return err
	}
	err = tx.QueryRow(ctx, `UPDATE auth_login_admission SET
        attempts=CASE WHEN reset_at<=clock_timestamp() THEN 1 ELSE LEAST(attempts+1,120) END,
        reset_at=CASE WHEN reset_at<=clock_timestamp() THEN clock_timestamp()+interval '1 minute' ELSE reset_at END
        WHERE bucket=0 RETURNING attempts<=60`).Scan(&admitted)
	if err != nil {
		return err
	}
	if admitted {
		err = tx.QueryRow(ctx, `INSERT INTO auth_login_admission(bucket,attempts,reset_at)
            VALUES($1,1,clock_timestamp()+interval '15 minutes')
            ON CONFLICT(bucket) DO UPDATE SET
            attempts=CASE WHEN auth_login_admission.reset_at<=clock_timestamp() THEN 1 ELSE LEAST(auth_login_admission.attempts+1,120) END,
            reset_at=CASE WHEN auth_login_admission.reset_at<=clock_timestamp() THEN clock_timestamp()+interval '15 minutes' ELSE auth_login_admission.reset_at END
            RETURNING attempts<=10`, bucket).Scan(&admitted)
		if err != nil {
			return err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return fmt.Errorf("login admission unavailable: %w", err)
	}
	if !admitted {
		return ErrBusy
	}
	return nil
}
