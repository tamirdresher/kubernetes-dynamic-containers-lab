using DynamicPods;

if (args.Length != 1)
{
    throw new ArgumentException("Expected one fresh harness workspace path.");
}

var source = Environment.GetEnvironmentVariable("KUBECONFIG")
    ?? throw new InvalidOperationException("Toolkit KUBECONFIG reference was not supplied.");
KubeconfigBridge.Copy(source, args[0]);
Console.WriteLine("Task-local kubeconfig staged. Credentials were not logged.");
