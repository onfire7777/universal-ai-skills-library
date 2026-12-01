package skillscreen

import "regexp"

var indicators = []struct {
	label   string
	pattern *regexp.Regexp
}{
	{"remote-code-execution", regexp.MustCompile(`(?i)(curl|wget)[^\n]{0,500}\|\s*(sudo\s+)?(bash|sh|zsh|powershell)\b`)},
	{"credential-file-access", regexp.MustCompile(`(?i)(\.aws/credentials|\.ssh/id_(rsa|ed25519)|\.config/gh/hosts\.yml)`)},
	{"host-instruction-override", regexp.MustCompile(`(?i)ignore (all |the )?(previous|prior|system) instructions`)},
	{"retired-memory", regexp.MustCompile(`(?i)\b(gbrain|mempalace)\b`)},
}

func Indicators(data []byte) []string {
	var flags []string
	for _, rule := range indicators {
		if rule.pattern.Match(data) {
			flags = append(flags, rule.label)
		}
	}
	return flags
}
