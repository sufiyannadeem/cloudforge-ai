package main

import (
	"net/http"
	"os"
	"strconv"
	"time"
)

func main() {
	if len(os.Args) != 3 {
		os.Exit(1)
	}
	port, e := strconv.Atoi(os.Args[1])
	if e != nil || port < 1 || port > 65535 || len(os.Args[2]) == 0 || os.Args[2][0] != '/' {
		os.Exit(1)
	}
	client := &http.Client{Timeout: 3 * time.Second, Transport: &http.Transport{Proxy: nil}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	response, e := client.Get("http://127.0.0.1:" + strconv.Itoa(port) + os.Args[2])
	if e != nil {
		os.Exit(1)
	}
	defer response.Body.Close()
	if response.StatusCode != 200 {
		os.Exit(1)
	}
}
