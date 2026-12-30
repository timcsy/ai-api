package main

import (
	"fmt"
	"os/exec"
	"time"
)

func main() {
	cmd := exec.Command(`C:\Windows\System32\dism.exe`, "/English", "/Online", "/Add-ProvisionedAppxPackage", `/PackagePath:C:\p\c.msix`, `/LicensePath:C:\p\l.xml`, "/Region:all")
	out, _ := cmd.StdoutPipe()
	begun := time.Now()
	_ = cmd.Start()
	b := make([]byte, 4096)
	for {
		n, err := out.Read(b)
		if n > 0 {
			fmt.Printf("AT %.1fs %q\n", time.Since(begun).Seconds(), b[:n])
		}
		if err != nil {
			break
		}
	}
	fmt.Println("AT end", time.Since(begun), cmd.Wait())
}
