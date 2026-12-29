using Aspire.Hosting;
using Aspire.Hosting.ApplicationModel;
using DynamicPods;
using YamlDotNet.Serialization;
using YamlDotNet.Serialization.NamingConventions;

if (args.Length != 1)
{
    throw new ArgumentException("Supply an owned test workspace underneath aspire/local.");
}

var root = Path.GetFullPath(args[0]);
Directory.CreateDirectory(root);
var passed = 0;
void Check(bool condition, string message)
{
    if (!condition)
    {
        throw new InvalidOperationException(message);
    }
}
void Test(string name, Action body)
{
    body();
    passed++;
    Console.WriteLine($"PASS {name}");
}
void Reject<T>(Action body) where T : Exception
{
    try { body(); }
    catch (T) { return; }
    throw new InvalidOperationException($"Expected {typeof(T).Name}.");
}

Test("required feature gates survive actual typed configuration serialization", () =>
{
    var config = new KindConfigModel();
    config.Nodes.Add(new KindNodeModel());
    ExperimentGraph.ConfigureKind(config);
    var yaml = new SerializerBuilder()
        .WithNamingConvention(CamelCaseNamingConvention.Instance).Build().Serialize(config);
    Check(yaml.Contains("DynamicContainers: true", StringComparison.Ordinal),
        "DynamicContainers was not enabled.");
    Check(yaml.Contains("DynamicNodeLocalEphemeralVolumes: true", StringComparison.Ordinal),
        "DynamicNodeLocalEphemeralVolumes was not enabled.");
});

Test("kubeconfig isolation rejects default temp and caller context", () =>
{
    var local = Path.Combine(root, "paths");
    var temp = Path.Combine(local, "t");
    var config = Path.Combine(temp, "aspire-kind", ExperimentOptions.ClusterName, "kubeconfig.yaml");
    ExperimentOptions.ValidateKubeconfigIsolation(local, temp, config);
    Reject<InvalidOperationException>(() =>
        ExperimentOptions.ValidateKubeconfigIsolation(local, Path.Combine(root, "other-temp"), config));
    Reject<InvalidOperationException>(() =>
        ExperimentOptions.ValidateKubeconfigIsolation(local, temp, Path.Combine(root, "user-config")));
    Reject<InvalidOperationException>(() =>
        ExperimentOptions.ValidateKubeconfigIsolation(local, temp, null));
});

Test("bridge does not replace kubeconfig or touch an existing owned run", () =>
{
    var source = Path.Combine(root, "fixture-config");
    File.WriteAllText(source, "non-credential test fixture");
    var fresh = Path.Combine(root, "bridge-fresh");
    KubeconfigBridge.Copy(source, fresh);
    var destination = Path.Combine(fresh, "local", "kubeconfig");
    Check(File.ReadAllText(destination) == File.ReadAllText(source), "Bridge changed configuration.");
    Reject<IOException>(() => KubeconfigBridge.Copy(source, fresh));
    var owned = Path.Combine(root, "bridge-owned");
    Directory.CreateDirectory(Path.Combine(owned, "local"));
    File.WriteAllText(Path.Combine(owned, "local", "ownership.json"), "{}");
    Reject<InvalidOperationException>(() => KubeconfigBridge.Copy(source, owned));
    Check(!File.Exists(Path.Combine(owned, "local", "kubeconfig")), "Bridge changed an owned run.");
});

if (Environment.GetEnvironmentVariable("DYNAMIC_PODS_TEST_ALIAS") is { Length: > 0 } alias)
{
    Test("Windows short runtime alias resolves only to the exact owned directory", () =>
    {
        var local = Directory.GetParent(root)?.FullName
            ?? throw new InvalidOperationException("The check directory has no owned parent.");
        var config = Path.Combine(alias, "aspire-kind", ExperimentOptions.ClusterName, "kubeconfig.yaml");
        ExperimentOptions.ValidateKubeconfigIsolation(local, alias, config);
        Reject<InvalidOperationException>(() =>
            ExperimentOptions.ValidateKubeconfigIsolation(Path.Combine(local, "foreign"), alias, config));
    });
}

Test("harness graph requires healthy toolkit cluster and successful preceding tasks", () =>
{
    var builder = DistributedApplication.CreateBuilder(new DistributedApplicationOptions
    {
        ProjectDirectory = Path.GetFullPath(
            Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "AppHost"))
    });
    var resources = ExperimentGraph.Add(builder, new(
        Path.Combine(root, "harness"),
        "localhost/dynamic-containers-lab-runtime:1.38.0", "python", 2, 6,
        new("base.tar", new string('a', 64), "worker.tar", new string('b', 64))));
    var bridge = builder.Resources.Single(r => r.Name == "harness-config");
    void Depends(IResource resource, IResource dependency, WaitType type)
    {
        Check(resource.Annotations.OfType<WaitAnnotation>()
            .Any(w => ReferenceEquals(w.Resource, dependency) && w.WaitType == type && w.ExitCode == 0),
            $"{resource.Name} does not wait on {dependency.Name}.");
    }
    Depends(bridge, resources.Cluster.Resource, WaitType.WaitUntilHealthy);
    Depends(resources.Bootstrap.Resource, bridge, WaitType.WaitForCompletion);
    Depends(resources.Preparation.Resource, resources.Bootstrap.Resource, WaitType.WaitForCompletion);
    Depends(resources.Smoke.Resource, resources.Preparation.Resource, WaitType.WaitForCompletion);
    Check(resources.Smoke.Resource.Annotations.OfType<ExplicitStartupAnnotation>().Any(),
        "Smoke must remain explicitly gated until the runtime owner verifies the preparation receipt.");
    Depends(resources.Pilot.Resource, resources.Smoke.Resource, WaitType.WaitForCompletion);
    Depends(resources.Measured.Resource, resources.Pilot.Resource, WaitType.WaitForCompletion);
    Depends(resources.MeasuredSecond.Resource, resources.Measured.Resource, WaitType.WaitForCompletion);
    Depends(resources.Analysis.Resource, resources.MeasuredSecond.Resource, WaitType.WaitForCompletion);
    Depends(builder.Resources.Single(r => r.Name == "failure-dependent"),
        builder.Resources.Single(r => r.Name == "expected-nonzero"), WaitType.WaitForCompletion);
    Check(builder.Resources.OfType<KindClusterResource>().Count() == 1,
        "Expected the actual toolkit cluster resource.");
    // Do not Build/Start the AppHost: these are model-only checks, never cluster operations.
});

Console.WriteLine($"{passed} focused checks passed; no AppHost or Kubernetes runtime was started.");
