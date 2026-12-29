//go:build !windows

package main

import (
	"fmt"
	"os"
)

// Only Windows is supported; this lets the tests run anywhere.
func codexRunning() bool { return false }

func openBrowser(url string) error {
	fmt.Println(url)
	return nil
}

func tell(message string) { fmt.Fprintln(os.Stderr, message) }
