using DynamicPods;

var builder = DistributedApplication.CreateBuilder(args);
var options = ExperimentOptions.FromEnvironment(builder.AppHostDirectory);
ExperimentGraph.Add(builder, options);
builder.Build().Run();
