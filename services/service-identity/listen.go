package identity

import "os"

// ListenAddress confines native HTTP to the pod when the authenticated bridge is
// required. The bridge never replaces the signed request authorization layer.
func ListenAddress(port string) string {
	if os.Getenv("CLOUDFORGE_INTERNAL_TLS") == "required" {
		return "127.0.0.1:" + port
	}
	return ":" + port
}
