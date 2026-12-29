namespace DynamicPods;

public static class KubeconfigBridge
{
    public static void Copy(string source, string harnessRoot)
    {
        var local = Path.Combine(Path.GetFullPath(harnessRoot), "local");
        if (File.Exists(Path.Combine(local, "ownership.json")))
        {
            throw new InvalidOperationException("Refusing to overwrite an owned experiment's kubeconfig.");
        }

        Directory.CreateDirectory(local);
        using var input = File.OpenRead(source);
        using var output = new FileStream(
            Path.Combine(local, "kubeconfig"), FileMode.CreateNew, FileAccess.Write, FileShare.None);
        input.CopyTo(output);
    }
}
