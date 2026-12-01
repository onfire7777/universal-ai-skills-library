package managedruntime

const nodeVersion = "v24.23.0"
const gsdDigest = "13dd37bedca79f3f7ab67d862e73100d852a9c8229e0b7651db4365c363eb087"

var nodeAssets = map[string]asset{
	"darwin/amd64":  {file: "node-v24.23.0-darwin-x64.tar.gz", sha: "fea7684ed898b204119a840a8283e7062eb61c5a185c1965996d2ebfc36ef666"},
	"darwin/arm64":  {file: "node-v24.23.0-darwin-arm64.tar.gz", sha: "fceeebf57c1f4f18aa6aa92114e60e3a55fa8a31210fffac52a2886b24a957c6"},
	"linux/amd64":   {file: "node-v24.23.0-linux-x64.tar.gz", sha: "87245483164e626bcc267117435d5642609c53df37a26cc51d9545cc9956b49a"},
	"linux/arm64":   {file: "node-v24.23.0-linux-arm64.tar.gz", sha: "bf65da170e4379961830989f2ae8e56cc537797ff836568da955ea66a267a7fd"},
	"windows/amd64": {file: "win-x64/node.exe", sha: "1a86b01b32f129527aaf4226c334a8f75a0d318fd021c9f05112f3b8bac08c25"},
	"windows/arm64": {file: "win-arm64/node.exe", sha: "b0cb4f8d5abca68fcdca28271d3971b0619e7d395e44141b0171149b8d54e77d"},
}
