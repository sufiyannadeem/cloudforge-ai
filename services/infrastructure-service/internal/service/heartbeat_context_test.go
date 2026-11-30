package service

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/google/uuid"
)

type blockingHeartbeatStore struct {
	mockResourceStore
	started  chan struct{}
	result   chan error
	released chan error
}

func (s *blockingHeartbeatStore) HeartbeatExecutionLease(
	ctx context.Context,
	_ uuid.UUID,
	_ string,
	_ int64,
	_ time.Duration,
) error {
	close(s.started)
	<-ctx.Done()
	err := ctx.Err()
	s.result <- err
	return err
}

func (s *blockingHeartbeatStore) ReleaseExecutionLease(
	ctx context.Context,
	id uuid.UUID,
	owner string,
	token int64,
) error {
	err := ctx.Err()
	if err == nil {
		err = s.mockResourceStore.ReleaseExecutionLease(
			ctx, id, owner, token,
		)
	}
	s.released <- err
	return err
}

func TestInFlightHeartbeatObservesExecutionCancellation(t *testing.T) {
	store := &blockingHeartbeatStore{
		started:  make(chan struct{}),
		result:   make(chan error, 1),
		released: make(chan error, 1),
	}

	svc := NewProvisioningService(store, &mockProvisionRunner{})
	svc.heartbeatInterval = 10 * time.Millisecond
	svc.leaseTTL = 30 * time.Second

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	execCtx, cleanup, _, _, err := svc.acquireExecutionOwnership(
		ctx, uuid.New(), "plan",
	)
	if err != nil {
		t.Fatal(err)
	}
	defer cleanup()
	defer cancel()

	select {
	case <-store.started:
	case <-time.After(2 * time.Second):
		t.Fatal("heartbeat did not start")
	}

	cancel()

	select {
	case err := <-store.result:
		if !errors.Is(err, context.Canceled) {
			t.Fatalf("expected context cancellation, got %v", err)
		}
	case <-time.After(time.Second):
		t.Fatal("in-flight heartbeat ignored execution cancellation")
	}

	if !errors.Is(execCtx.Err(), context.Canceled) {
		t.Fatal("execution context was not cancelled")
	}

	cleanup()

	select {
	case err := <-store.released:
		if err != nil {
			t.Fatalf("lease release failed: %v", err)
		}
	case <-time.After(time.Second):
		t.Fatal("lease was not released")
	}
}
