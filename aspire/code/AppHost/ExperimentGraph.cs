using Aspire.Hosting;
using Aspire.Hosting.ApplicationModel;
using System.Runtime.InteropServices;
using System.Text;

namespace DynamicPods;

public sealed record ExperimentOptions(
    string HarnessRoot,
    string NodeImage,
    string Python,
    int PilotRounds,
    int MeasuredRounds,
    RuntimePreparation Preparation)
{
    public const string ClusterName = "dynamic-containers-lab";

    public static ExperimentOptions FromEnvironment(string appHostDirectory)
    {
        if (Environment.GetEnvironmentVariable("DYNAMIC_PODS_RUNTIME_HANDOFF") != "approved")
        {
            throw new InvalidOperationException(
                "Runtime ownership has not been explicitly transferred. No resources will be started.");
        }

        var localRoot = Path.GetFullPath(Path.Combine(appHostDirectory, "..", "..", "local"));
        ValidateKubeconfigIsolation(
            localRoot, Path.GetTempPath(), Environment.GetEnvironmentVariable("KUBECONFIG"));
        var root = Environment.GetEnvironmentVariable("DYNAMIC_PODS_HARNESS_ROOT");
        if (string.IsNullOrWhiteSpace(root))
        {
            throw new InvalidOperationException(
                "Set DYNAMIC_PODS_HARNESS_ROOT to a fresh, owner-approved copy of the unchanged harness. " +
                "Do not point at an active experiment.");
        }

        root = Path.GetFullPath(root, appHostDirectory);
        var ownedPrefix = Path.TrimEndingDirectorySeparator(localRoot) + Path.DirectorySeparatorChar;
        if (!root.StartsWith(ownedPrefix, StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException("The fresh harness root must remain inside this integration's local directory.");
        }
        if (File.Exists(Path.Combine(root, "local", "ownership.json")))
        {
            throw new InvalidOperationException("Existing ownership receipt: refusing to reuse a previous runtime.");
        }

        foreach (var script in new[] { "cluster.py", "smoke.py", "benchmark.py", "analyze.py" })
        {
            if (!File.Exists(Path.Combine(root, "code", script)))
            {
                throw new FileNotFoundException($"Frozen harness entrypoint is missing: {script}");
            }
        }
        Directory.CreateDirectory(Path.Combine(root, "evidence"));

        string Required(string name) =>
            Environment.GetEnvironmentVariable(name) is { Length: > 0 } value
                ? value : throw new InvalidOperationException($"Required runtime setting: {name}");
        int Rounds(string name, int fallback)
        {
            var value = Environment.GetEnvironmentVariable(name);
            return value is null ? fallback
                : int.TryParse(value, out var rounds) && rounds > 0 ? rounds
                : throw new InvalidOperationException($"{name} must be a positive integer.");
        }
        return new(root, Required("DYNAMIC_PODS_NODE_IMAGE"),
            Environment.GetEnvironmentVariable("DYNAMIC_PODS_PYTHON") ?? "python",
            Rounds("DYNAMIC_PODS_PILOT_ROUNDS", 2),
            Rounds("DYNAMIC_PODS_MEASURED_ROUNDS", 6), new(
                Required("DYNAMIC_PODS_BASE_ARCHIVE"),
                Required("DYNAMIC_PODS_BASE_ARCHIVE_SHA256"),
                Required("DYNAMIC_PODS_WORKER_ARCHIVE"),
                Required("DYNAMIC_PODS_WORKER_ARCHIVE_SHA256")));
    }

    public static void ValidateKubeconfigIsolation(
        string localRoot, string effectiveTempPath, string? processKubeconfig)
    {
        var expectedTemp = Path.GetFullPath(Path.Combine(localRoot, "t"));
        var actualTemp = Path.TrimEndingDirectorySeparator(Path.GetFullPath(effectiveTempPath));
        var canonicalTemp = actualTemp;
        if (OperatingSystem.IsWindows() && Directory.Exists(actualTemp))
        {
            var drive = Path.GetPathRoot(actualTemp)
                ?? throw new InvalidOperationException("The runtime directory has no filesystem root.");
            var device = new StringBuilder(32768);
            if (drive.Length == 3 && QueryDosDevice(drive[..2], device, (uint)device.Capacity) != 0 &&
                device.ToString().StartsWith(@"\??\", StringComparison.Ordinal))
            {
                var target = device.ToString().Split('\0')[0][4..];
                canonicalTemp = Path.GetFullPath(Path.Combine(target, actualTemp[drive.Length..]));
            }
            var buffer = new StringBuilder(32768);
            if (GetLongPathName(canonicalTemp, buffer, (uint)buffer.Capacity) == 0)
            {
                throw new InvalidOperationException("Cannot canonicalize the existing task-local runtime directory.");
            }
            canonicalTemp = buffer.ToString();
        }
        var expectedKubeconfig = Path.Combine(actualTemp, "aspire-kind", ClusterName, "kubeconfig.yaml");
        if (!string.Equals(expectedTemp, canonicalTemp, StringComparison.OrdinalIgnoreCase) ||
            string.IsNullOrWhiteSpace(processKubeconfig) ||
            !string.Equals(expectedKubeconfig, Path.GetFullPath(processKubeconfig),
                StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException(
                "Set process-local TMP/TEMP and KUBECONFIG using the documented task-local paths. " +
                "Toolkit creation and cleanup must not read or modify the user's kubeconfig.");
        }
    }

    [DllImport("kernel32.dll", EntryPoint = "GetLongPathNameW",
        CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern uint GetLongPathName(string path, StringBuilder buffer, uint bufferLength);

    [DllImport("kernel32.dll", EntryPoint = "QueryDosDeviceW",
        CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern uint QueryDosDevice(string device, StringBuilder target, uint bufferLength);
}

public sealed record RuntimePreparation(
    string BaseArchive, string BaseSha256, string WorkerArchive, string WorkerSha256);

public sealed record ExperimentResources(
    IResourceBuilder<KindClusterResource> Cluster,
    IResourceBuilder<ExecutableResource> Bootstrap,
    IResourceBuilder<ExecutableResource> Preparation,
    IResourceBuilder<ExecutableResource> Smoke,
    IResourceBuilder<ExecutableResource> Pilot,
    IResourceBuilder<ExecutableResource> Measured,
    IResourceBuilder<ExecutableResource> MeasuredSecond,
    IResourceBuilder<ExecutableResource> Analysis);

public static class ExperimentGraph
{
    public static void ConfigureKind(KindConfigModel config)
    {
        config.FeatureGates = new Dictionary<string, bool>
        {
            ["DynamicContainers"] = true,
            ["DynamicNodeLocalEphemeralVolumes"] = true
        };
    }

    public static ExperimentResources Add(
        IDistributedApplicationBuilder builder, ExperimentOptions options)
    {
        var cluster = builder.AddKindCluster(ExperimentOptions.ClusterName)
            .WithNodeImage(options.NodeImage)
            .WithKindConfig(ConfigureKind)
            .WithClusterLifetime(ClusterLifetime.Session);

        var bridge = builder.AddDotnetProject("harness-config",
                Path.Combine(builder.AppHostDirectory, "..", "HarnessBridge", "HarnessBridge.csproj"))
            .WithReference(cluster)
            .WithArgs(options.HarnessRoot)
            .WaitFor(cluster);

        IResourceBuilder<ExecutableResource> Harness(string name, params string[] arguments) =>
            builder.AddExecutable(name, options.Python, options.HarnessRoot, arguments)
                .WithEnvironment("PYTHONDONTWRITEBYTECODE", "1")
                .WithEnvironment("KUBECONFIG", Path.Combine(options.HarnessRoot, "local", "kubeconfig"))
                .WithEnvironment("KIND_EXPERIMENTAL_PROVIDER", "podman");

        var bootstrap = Harness("harness-bootstrap", Path.Combine("code", "cluster.py"))
            .WaitForCompletion(bridge);
        var preparation = Harness("runtime-preparation",
                Path.GetFullPath(Path.Combine(builder.AppHostDirectory, "..", "prepare_runtime.py")),
                options.HarnessRoot,
                options.Preparation.BaseArchive, options.Preparation.BaseSha256,
                options.Preparation.WorkerArchive, options.Preparation.WorkerSha256)
            .WaitForCompletion(bootstrap);
        var smoke = Harness("dynamic-api-smoke", Path.Combine("code", "smoke.py"))
            .WithExplicitStart()
            .WaitForCompletion(preparation);
        var pilot = Harness("benchmark-pilot", Path.Combine("code", "benchmark.py"),
                "--phase", "pilot", "--rounds", options.PilotRounds.ToString())
            .WaitForCompletion(smoke);
        var measured = Harness("benchmark-measured-a", Path.Combine("code", "benchmark.py"),
                "--phase", "measured", "--rounds", options.MeasuredRounds.ToString())
            .WaitForCompletion(pilot);
        var measuredSecond = Harness("benchmark-measured-b", Path.Combine("code", "benchmark.py"),
                "--phase", "measured", "--rounds", options.MeasuredRounds.ToString())
            .WaitForCompletion(measured);
        var analysis = Harness("benchmark-analysis", Path.Combine("code", "analyze.py"))
            .WaitForCompletion(measuredSecond);

        var expectedFailure = Harness("expected-nonzero",
                "-c", "print('Intentional Aspire exit-propagation check'); raise SystemExit(23)")
            .WithExplicitStart();
        Harness("failure-dependent", "-c", "print('ERROR: failed dependency was ignored')")
            .WaitForCompletion(expectedFailure);
        return new(cluster, bootstrap, preparation, smoke, pilot, measured, measuredSecond, analysis);
    }
}
