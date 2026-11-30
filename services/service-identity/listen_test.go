package identity

import "testing"

func TestRequiredTLSConfinesNativeHTTP(t *testing.T) {
	t.Setenv("CLOUDFORGE_INTERNAL_TLS", "required")
	if ListenAddress("8080") != "127.0.0.1:8080" {
		t.Fatal("native plaintext escaped pod")
	}
	t.Setenv("CLOUDFORGE_INTERNAL_TLS", "")
	if ListenAddress("8080") != ":8080" {
		t.Fatal("local development listener changed")
	}
}
