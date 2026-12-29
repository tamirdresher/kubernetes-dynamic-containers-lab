using System.Text;
const string marker = "harmless-toolchain-fixture-v1";
const string html = """
<!doctype html><html><head><title>Dynamic toolchain fixture</title></head>
<body><h1 id="marker">harmless-toolchain-fixture-v1</h1>
<button id="check" onclick="document.getElementById('result').textContent='Browser executed JavaScript'">Check</button>
<p id="result">Waiting</p></body></html>
""";
File.WriteAllText("/workspace/index.html", html, new UTF8Encoding(false));
File.WriteAllText("/workspace/build.marker", marker + "\n", new UTF8Encoding(false));
Console.WriteLine("BUILT_ARTIFACT_AND_MARKER " + marker);
