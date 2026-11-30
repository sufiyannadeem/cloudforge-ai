// Stdlib-only Go TLS/RESP probe. Mirrors the TLS settings Argo CD's go-redis client builds (RootCAs + Certificates +
// ServerName => Go's full hostname verification). Usage: tlsclient ADDR SERVERNAME CA CERT KEY  (password in $REDISCLI_AUTH)
// Prints PONG on success; exits 2 on TLS failure.
package main

import (
	"bufio"
	"crypto/tls"
	"crypto/x509"
	"fmt"
	"net"
	"os"
	"time"
)

func main() {
	a := os.Args[1:]
	pool := x509.NewCertPool()
	ca, _ := os.ReadFile(a[2])
	pool.AppendCertsFromPEM(ca)
	cert, err := tls.LoadX509KeyPair(a[3], a[4])
	if err != nil {
		fmt.Println("keypair:", err)
		os.Exit(3)
	}
	cfg := &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: pool, Certificates: []tls.Certificate{cert}, ServerName: a[1]}
	c, err := tls.DialWithDialer(&net.Dialer{Timeout: 5 * time.Second}, "tcp", a[0], cfg)
	if err != nil {
		fmt.Println("tls:", err)
		os.Exit(2)
	}
	defer c.Close()
	c.SetDeadline(time.Now().Add(5 * time.Second))
	pw := os.Getenv("REDISCLI_AUTH")
	fmt.Fprintf(c, "*2\r\n$4\r\nAUTH\r\n$%d\r\n%s\r\n*1\r\n$4\r\nPING\r\n", len(pw), pw)
	r := bufio.NewReader(c)
	l1, _ := r.ReadString('\n')
	l2, _ := r.ReadString('\n')
	if l1 == "+OK\r\n" && l2 == "+PONG\r\n" {
		fmt.Println("PONG")
		return
	}
	fmt.Printf("resp: %q %q\n", l1, l2)
	os.Exit(4)
}
