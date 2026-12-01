package skills

import "testing"

func TestOfficialRegistrationReusesAliasAndRejectsConflicts(t *testing.T) {
	url := hostedProviders["posthog"]
	server := serverRegistration{Name: "analytics", Enabled: true, Auth: "oauth"}
	server.Transport.URL = url
	found, err := providerRegistration([]serverRegistration{server}, "posthog", url)
	if err != nil || found == nil || found.Name != "analytics" {
		t.Fatalf("existing official registration: %v %v", found, err)
	}
	alias := server
	server.Name = "posthog"
	server.Transport.URL = "https://example.invalid/mcp"
	if _, err := providerRegistration([]serverRegistration{alias, server}, "posthog", url); err == nil {
		t.Fatal("unrelated server name collision was accepted")
	}
	server.Transport.URL = url
	server.Enabled = false
	if _, err := providerRegistration([]serverRegistration{alias, server}, "posthog", url); err == nil {
		t.Fatal("disabled connection was accepted")
	}
}
