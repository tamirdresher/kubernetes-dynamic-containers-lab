set -eu
test "$(id -u)" = 1000
test ! -e /var/run/secrets/kubernetes.io/serviceaccount/token
mkdir -p /workspace/src
cd /workspace/src
cp /scripts/Fixture.csproj /scripts/Program.cs /scripts/NuGet.Config .
dotnet --version
dotnet build Fixture.csproj --configfile NuGet.Config -p:NuGetAudit=false -o /workspace/out --nologo
dotnet /workspace/out/Fixture.dll
cd /workspace
sha256sum index.html > site.sha256
cat build.marker site.sha256
echo DOTNET_BUILD_PASS
