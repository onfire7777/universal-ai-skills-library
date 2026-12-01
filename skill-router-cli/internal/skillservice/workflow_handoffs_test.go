package skillservice

import (
	"slices"
	"testing"
)

func TestNaturalHandoffsConsumeCheckedResults(t *testing.T) {
	for _, prompt := range []string{
		"Prepare the quarterly workbook. Then check it for duplicate rows. From the cleaned rows, calculate the total.",
		"Write an API definition. Lint that specification. Next generate a client from the validated definition.",
		"Create a recording. Normalize the assembled recording. Finally measure the finished recording.",
	} {
		r := naturalRequirements(prompt)
		if len(r) != 3 || !slices.Equal(r[1].DependsOn, []string{r[0].ID}) || !slices.Equal(r[2].DependsOn, []string{r[1].ID}) {
			t.Errorf("ordered inputs lost in %s: %+v", prompt, r)
		}
	}
}

func TestCoordinatedHandoffKeepsIndependentArtifactsSeparate(t *testing.T) {
	requests := []struct {
		prompt string
		linked bool
	}{
		{"Plot the monthly totals. Review the finished chart and write alt text explaining the trend.", true},
		{"Plot the monthly totals. Review the finished chart and create a calendar invitation.", false},
		{"Read the proposal. Convert the approved artwork to PDF.", false},
	}
	for _, request := range requests {
		r := naturalRequirements(request.prompt)
		if (len(r[len(r)-1].DependsOn) != 0) != request.linked {
			t.Errorf("unexpected dependency in %s: %+v", request.prompt, r)
		}
	}
}
