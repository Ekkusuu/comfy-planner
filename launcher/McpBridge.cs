// Comfy Planner MCP bridge: comfy-planner-mcp.exe
//
// A small console program that an AI agent starts as a "local" (stdio) MCP server. It reads JSON-RPC messages from
// its standard input, forwards them to the Comfy Planner app (http://127.0.0.1:8765/mcp) and writes the answers to
// its standard output, one JSON message per line. The point of it: the agent always manages to start this program,
// and the program starts the app when a tool is called and the app is not running. A remote (http) MCP server cannot do that: when the
// app is down the agent just gets "connection refused" and never tries again.
//
// Agent configuration (the exe sits next to "Comfy Planner.exe"):
//   { "mcpServers": { "comfy-planner": { "command": "C:\\...\\Comfy Planner\\comfy-planner-mcp.exe" } } }
//
// What it does:
//   * Opening an agent does not start the app. The handshake ("initialize"), "ping" and the lists ("tools/list" and
//     the like) are answered from data\mcp-cache.json while the app is down: the app's last answers to them, saved
//     whenever they pass through the bridge. The cache is used only by the same build of the bridge and of
//     app\mcp_server.py; when it has no answer (the very first start), the app is started for it as below.
//   * Anything else (a tool call) starts "Comfy Planner.exe --background" if the app is down (tray icon and server,
//     no window; a copy that is already running is left alone) and waits for the server to answer.
//   * Every message from the agent is POSTed on its own thread, so a slow tool call (wait_for_results) never holds
//     up a ping or a cancellation. A "notifications/cancelled" also drops the HTTP request of the call it names.
//   * The answer may be plain JSON or a server-sent-event stream; both come out as one line per message.
//     Notifications (HTTP 202, empty body) produce no output.
//   * If the app goes away while the agent is running (connection refused, an unknown session after a restart),
//     it starts the app again if needed, repeats the "initialize" handshake when the server uses sessions, and
//     tries the message once more. Only a request that never reached the app is retried, so a tool call is never
//     run twice. If it still fails, the agent gets a JSON-RPC error for that request id.
//   * When the agent closes stdin, the session (if any) is deleted and the program exits. The app keeps running.
//   * "Update now" in the app replaces this exe: Setup asks every bridge to exit (a named event), and a bridge started
//     while that Setup runs exits at once (installer\comfy-planner.iss). The agent then has to start its server again.
//
// Not supported on purpose: the optional GET stream for messages the server starts by itself. The app runs its MCP
// server stateless with JSON answers (app/mcp_server.py), so it never sends any.
//
// Only protocol goes to stdout. Everything else goes to stderr and to data\logs\mcp-bridge.log (kept below
// LogCapBytes, older copies are .1 to .3).
//
// Built with the .NET Framework C# compiler, so the code is plain C# 5 (no string interpolation, no ?. etc.).
// Build with launcher\build.ps1. Needs no packages: System.Net.Http and System.Web.Extensions ship with Windows.

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace ComfyPlanner
{
    // One JSON-RPC message from the agent, as far as the bridge needs to understand it.
    internal sealed class Message
    {
        public string Line;             // the message exactly as it came in
        public string Method;           // null for a response the agent sends back to the server
        public string IdJson;           // the id as JSON text (a number or a quoted string), null if there is none
        public bool Replied;            // something was written to stdout for this message

        public bool IsRequest
        {
            get { return Method != null && IdJson != null; }
        }
    }

    internal static class McpBridge
    {
        // Where the app listens. Keep in sync with config/app.toml and launcher\Launcher.cs.
        private const string AppUrl = "http://127.0.0.1:8765";
        private const string McpUrl = AppUrl + "/mcp";
        private const string AppExeName = "Comfy Planner.exe";

        // Names shared with Setup. Keep in sync with installer\comfy-planner.iss and launcher\Launcher.cs.
        private const string RunningMutexName = "Local\\ComfyPlanner.Bridge";       // held while a bridge runs
        private const string QuitEventName = "Local\\ComfyPlanner.BridgeQuit";      // set by Setup: exit now
        private const string UpdateMutexName = "Local\\ComfyPlanner.Updating";      // held by Setup during "Update now"

        private const int FirstStartWaitSeconds = 900;      // no .venv yet: the first start installs the Python packages
        private const int StartWaitSeconds = 300;           // the same limits as the launcher's own wait for the server
        private const int RetryAfterFailureSeconds = 30;    // after a failed start, answer at once for this long instead of waiting again
        private const int ExitWaitSeconds = 5;              // at the end of stdin, how long calls that are still running may finish
        private const long LogCapBytes = 1024 * 1024;       // mcp-bridge.log is renamed to .1 (.1 to .2, .2 to .3) at this size

        private static string _root;                        // the folder of this exe: the Comfy Planner folder
        private static string _logPath;
        private static HttpClient _http;                    // MCP calls: no timeout, a tool call can take minutes
        private static HttpClient _probe;                   // health checks and the session delete: 10 seconds
        private static StreamWriter _stdout;
        private static readonly JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };

        private static readonly object OutLock = new object();
        private static readonly object LogLock = new object();
        private static readonly object AppLock = new object();         // one start-up of the app at a time
        private static readonly object RecoverLock = new object();     // one recovery at a time
        private static readonly object StateLock = new object();       // the fields below
        private static readonly Dictionary<string, CancellationTokenSource> InFlight = new Dictionary<string, CancellationTokenSource>();

        private static string _sessionId;                   // Mcp-Session-Id of the server, if it uses sessions
        private static string _protocolVersion;             // negotiated in "initialize", sent as MCP-Protocol-Version
        private static Message _initialize;                 // the agent's handshake, kept to repeat it after a restart
        private static Message _initialized;
        private static int _generation;                     // grows each time the app was started or the session renewed
        private static DateTime _startFailedAt;             // when the last start of the app failed (default = never)
        private static string _startError;                  // why
        private static Mutex _running;                      // open for as long as this bridge runs
        private static bool _handshakeFromCache;            // "initialize" was answered from the cache: the app has not seen it

        // The cache of answers that let an agent start without the app (see the top of this file).
        private static readonly object CacheLock = new object();
        private static string _cachePath;
        private static string _cacheStamp;                  // the build the cached answers belong to
        private static Dictionary<string, object> _cache = new Dictionary<string, object>();    // key -> result JSON text
        private static EventWaitHandle _quit;

        private static int Main(string[] args)
        {
            ServicePointManager.DefaultConnectionLimit = 64;    // the default is 2: calls would queue behind each other
            ServicePointManager.Expect100Continue = false;

            _root = Path.GetDirectoryName(Process.GetCurrentProcess().MainModule.FileName);
            _logPath = Path.Combine(_root, "data\\logs\\mcp-bridge.log");

            if (Updating())
            {
                Log("Comfy Planner is being updated; start this server again when the update is done");
                return 1;
            }
            _running = new Mutex(false, RunningMutexName);
            _quit = new EventWaitHandle(false, EventResetMode.ManualReset, QuitEventName);
            ThreadPool.RegisterWaitForSingleObject(_quit, OnQuitSignal, null, Timeout.Infinite, true);

            _http = NewClient(Timeout.InfiniteTimeSpan);
            _probe = NewClient(TimeSpan.FromSeconds(10));

            // UTF-8 without a byte order mark, "\n" line ends, every line flushed at once.
            _stdout = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false), 65536);
            _stdout.AutoFlush = true;
            _stdout.NewLine = "\n";
            StreamReader input = new StreamReader(Console.OpenStandardInput(), new UTF8Encoding(false));

            Log("bridge started (pid " + Process.GetCurrentProcess().Id + ") in " + _root);
            LoadCache();

            List<Task> pending = new List<Task>();
            string line;
            while ((line = input.ReadLine()) != null)
            {
                line = line.Trim();
                if (line.Length == 0)
                {
                    continue;
                }
                Message message = Parse(line);
                Task task = Task.Factory.StartNew(delegate { Handle(message); }, TaskCreationOptions.LongRunning);
                pending.RemoveAll(delegate (Task t) { return t.IsCompleted; });
                pending.Add(task);
            }

            // The agent closed stdin: it is done. Give calls that are still running a moment, then stop them.
            Log("stdin closed");
            try
            {
                Task.WaitAll(pending.ToArray(), ExitWaitSeconds * 1000);
            }
            catch (Exception)
            {
            }
            lock (StateLock)
            {
                foreach (CancellationTokenSource source in InFlight.Values)
                {
                    source.Cancel();
                }
            }
            DeleteSession();
            Log("bridge exiting");
            return 0;
        }

        // ---------- "Update now" ----------

        private static bool Updating()
        {
            try
            {
                using (Mutex.OpenExisting(UpdateMutexName))
                {
                    return true;
                }
            }
            catch (Exception)
            {
                return false;       // there is no such mutex
            }
        }

        // Setup is about to replace this exe: drop the calls that are running and leave, so the file is free.
        private static void OnQuitSignal(object state, bool timedOut)
        {
            Log("Comfy Planner is being updated; exiting");
            lock (StateLock)
            {
                foreach (CancellationTokenSource source in InFlight.Values)
                {
                    source.Cancel();
                }
            }
            Environment.Exit(0);
        }

        private static HttpClient NewClient(TimeSpan timeout)
        {
            HttpClientHandler handler = new HttpClientHandler();
            handler.UseProxy = false;       // this machine only: never through a proxy
            HttpClient client = new HttpClient(handler);
            client.Timeout = timeout;
            return client;
        }

        // ---------- one message ----------

        private static void Handle(Message message)
        {
            try
            {
                lock (StateLock)
                {
                    if (message.Method == "initialize")
                    {
                        _initialize = message;
                    }
                    else if (message.Method == "notifications/initialized")
                    {
                        _initialized = message;
                    }
                }

                if (AnswerWithoutApp(message))
                {
                    return;
                }
                if (message.Method == "initialize")
                {
                    EnsureAppUp("for the handshake");      // no saved answer: the app answers it, before anything else is sent
                }

                CancellationTokenSource source = new CancellationTokenSource();
                if (message.IsRequest)
                {
                    lock (StateLock)
                    {
                        InFlight[message.IdJson] = source;
                    }
                }
                else if (message.Method == "notifications/cancelled")
                {
                    CancelRequest(message);     // the notification itself is still passed on below
                }

                try
                {
                    int generation = _generation;
                    string error;
                    Outcome outcome = Post(message, true, source.Token, out error);

                    if (outcome == Outcome.NotDelivered)
                    {
                        // The app is not there (or lost our session). Bring it back and send the message once more.
                        if (Recover(message, generation, out error))
                        {
                            outcome = Post(message, true, source.Token, out error);
                        }
                        else
                        {
                            outcome = Outcome.Failed;
                        }
                    }
                    if (outcome == Outcome.NotDelivered)
                    {
                        outcome = Outcome.Failed;
                    }

                    if (outcome == Outcome.Failed)
                    {
                        Log("message " + Describe(message) + " failed: " + error);
                        if (message.IsRequest && !message.Replied)
                        {
                            WriteError(message, error);
                        }
                    }
                }
                finally
                {
                    if (message.IsRequest)
                    {
                        lock (StateLock)
                        {
                            InFlight.Remove(message.IdJson);
                        }
                    }
                }
            }
            catch (Exception ex)
            {
                Log("message " + Describe(message) + ": unexpected error: " + ex);
                if (message.IsRequest && !message.Replied)
                {
                    WriteError(message, "Comfy Planner MCP bridge error: " + ex.Message);
                }
            }
        }

        // "notifications/cancelled" names a request id: drop the HTTP request of that call. The agent does not
        // expect an answer to a call it cancelled, and closing the connection stops the call in the app.
        private static void CancelRequest(Message message)
        {
            try
            {
                Dictionary<string, object> body = Json.DeserializeObject(message.Line) as Dictionary<string, object>;
                Dictionary<string, object> parameters = body["params"] as Dictionary<string, object>;
                string id = Json.Serialize(parameters["requestId"]);
                CancellationTokenSource source;
                lock (StateLock)
                {
                    InFlight.TryGetValue(id, out source);
                }
                if (source != null)
                {
                    source.Cancel();
                }
            }
            catch (Exception)
            {
                // A cancellation we cannot read is only passed on.
            }
        }

        private enum Outcome
        {
            Ok,             // the app answered (or accepted a notification)
            NotDelivered,   // the request never reached a working app: safe to send again
            Cancelled,      // the agent cancelled the call, or is closing
            Failed          // an error: the text goes back to the agent
        }

        // POST one message and pass the answer on. With write = false the answer is read and thrown away (the
        // repeated handshake after a restart). error is set when the outcome is not Ok.
        private static Outcome Post(Message message, bool write, CancellationToken cancel, out string error)
        {
            error = null;
            string sessionSent;
            string protocol;
            lock (StateLock)
            {
                sessionSent = _sessionId;
                protocol = _protocolVersion;
            }

            HttpRequestMessage request = new HttpRequestMessage(HttpMethod.Post, McpUrl);
            request.Content = new StringContent(message.Line, new UTF8Encoding(false));
            request.Content.Headers.ContentType = new MediaTypeHeaderValue("application/json");
            request.Headers.TryAddWithoutValidation("Accept", "application/json, text/event-stream");
            request.Headers.ConnectionClose = true;         // a fresh connection each time: no stale one after an app restart
            if (message.Method != "initialize")
            {
                if (sessionSent != null)
                {
                    request.Headers.TryAddWithoutValidation("Mcp-Session-Id", sessionSent);
                }
                if (protocol != null)
                {
                    request.Headers.TryAddWithoutValidation("MCP-Protocol-Version", protocol);
                }
            }

            try
            {
                using (request)
                using (HttpResponseMessage response = _http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, cancel).GetAwaiter().GetResult())
                {
                    int status = (int)response.StatusCode;

                    if (message.Method == "initialize")
                    {
                        IEnumerable<string> ids;
                        if (response.Headers.TryGetValues("Mcp-Session-Id", out ids))
                        {
                            lock (StateLock)
                            {
                                _sessionId = First(ids);
                            }
                        }
                    }

                    if (status == 404 && sessionSent != null)
                    {
                        error = "the app no longer knows the session (HTTP 404)";
                        return Outcome.NotDelivered;
                    }
                    if (status == 503)
                    {
                        error = "the app is not ready (HTTP 503)";
                        return Outcome.NotDelivered;
                    }
                    if (status == 202 || status == 204)
                    {
                        return Outcome.Ok;
                    }
                    if (status != 200)
                    {
                        string text = response.Content.ReadAsStringAsync().GetAwaiter().GetResult();
                        error = "the app answered HTTP " + status + ": " + Shorten(text);
                        return Outcome.Failed;
                    }

                    string type = response.Content.Headers.ContentType == null ? "" : response.Content.Headers.ContentType.MediaType;
                    using (Stream body = response.Content.ReadAsStreamAsync().GetAwaiter().GetResult())
                    {
                        if (string.Equals(type, "text/event-stream", StringComparison.OrdinalIgnoreCase))
                        {
                            ReadEventStream(body, message, write);
                        }
                        else
                        {
                            string text = new StreamReader(body, Encoding.UTF8).ReadToEnd();
                            Pass(text, message, write);
                        }
                    }
                    return Outcome.Ok;
                }
            }
            catch (OperationCanceledException)
            {
                if (cancel.IsCancellationRequested)
                {
                    return Outcome.Cancelled;
                }
                error = "the request was cancelled";
                return Outcome.Failed;
            }
            catch (Exception ex)
            {
                if (cancel.IsCancellationRequested)
                {
                    return Outcome.Cancelled;
                }
                if (IsConnectFailure(ex))
                {
                    error = "the app is not answering on " + AppUrl;
                    return Outcome.NotDelivered;
                }
                // The connection broke after the request was sent: the call may have run, so it is not repeated.
                error = "the connection to the app broke: " + Innermost(ex).Message;
                return Outcome.Failed;
            }
        }

        // A server-sent-event stream: lines "data: ..." make up an event, a blank line ends it. Other fields
        // (event, id, retry) and comments are not needed here.
        private static void ReadEventStream(Stream body, Message message, bool write)
        {
            StreamReader reader = new StreamReader(body, Encoding.UTF8);
            StringBuilder data = new StringBuilder();
            bool any = false;
            string line;
            while ((line = reader.ReadLine()) != null)
            {
                if (line.Length == 0)
                {
                    if (any)
                    {
                        Pass(data.ToString(), message, write);
                    }
                    data.Length = 0;
                    any = false;
                }
                else if (line.StartsWith("data:", StringComparison.Ordinal))
                {
                    string value = line.Substring(5);
                    if (value.StartsWith(" ", StringComparison.Ordinal))
                    {
                        value = value.Substring(1);
                    }
                    if (any)
                    {
                        data.Append('\n');
                    }
                    data.Append(value);
                    any = true;
                }
            }
            if (any)
            {
                Pass(data.ToString(), message, write);      // the stream ended without a blank line
            }
        }

        // One JSON message from the app: write it to stdout as a single line.
        private static void Pass(string json, Message message, bool write)
        {
            json = json.Trim();
            if (json.Length == 0)
            {
                return;
            }

            if (message.Method == "initialize")
            {
                RememberProtocol(json);
            }
            SaveToCache(message, json);
            if (write)
            {
                WriteLine(OneLine(json));
                message.Replied = true;
            }
        }

        // The "initialize" answer says which protocol version was agreed; later requests name it in a header.
        private static void RememberProtocol(string json)
        {
            try
            {
                Dictionary<string, object> answer = Json.DeserializeObject(json) as Dictionary<string, object>;
                Dictionary<string, object> result = answer["result"] as Dictionary<string, object>;
                string version = result["protocolVersion"] as string;
                lock (StateLock)
                {
                    _protocolVersion = version;
                }
            }
            catch (Exception)
            {
                // No version in the answer: no header is sent, and the server assumes its default.
            }
        }

        // ---------- answers without the app ----------

        // The handshake, "ping" and the lists, while the app is down: answered from the cache so that opening an
        // agent does not start the app. True when the message was dealt with here.
        private static bool AnswerWithoutApp(Message message)
        {
            bool notification = message.Method == "notifications/initialized";
            bool ping = message.Method == "ping" && message.IsRequest;
            string key = message.IsRequest ? CacheKey(message) : null;
            string result = null;
            if (key != null)
            {
                lock (CacheLock)
                {
                    object value;
                    if (_cache.TryGetValue(key, out value))
                    {
                        result = value as string;
                    }
                }
            }
            if (!notification && !ping && result == null)
            {
                return false;
            }
            if (AppIsUp())
            {
                return false;       // the app answers itself, and its answer refreshes the cache
            }

            if (notification)
            {
                return true;        // kept in _initialized; it is sent along with "initialize" when the app starts
            }
            string json = "{\"jsonrpc\":\"2.0\",\"id\":" + message.IdJson + ",\"result\":" + (ping ? "{}" : result) + "}";
            if (message.Method == "initialize")
            {
                RememberProtocol(json);
                lock (StateLock)
                {
                    _handshakeFromCache = true;
                }
                Log("answered initialize from the cache; the app starts with the first tool call");
            }
            WriteLine(json);
            message.Replied = true;
            return true;
        }

        // Which answers are kept, and under what name: "initialize" by the protocol version the agent asks for,
        // a list by its method and page. null for anything else.
        private static string CacheKey(Message message)
        {
            string method = message.Method;
            bool list = method == "tools/list" || method == "prompts/list" || method == "resources/list" || method == "resources/templates/list";
            if (method != "initialize" && !list)
            {
                return null;
            }
            try
            {
                Dictionary<string, object> body = Json.DeserializeObject(message.Line) as Dictionary<string, object>;
                object raw;
                Dictionary<string, object> parameters = body != null && body.TryGetValue("params", out raw) ? raw as Dictionary<string, object> : null;
                object value = null;
                if (parameters != null)
                {
                    parameters.TryGetValue(method == "initialize" ? "protocolVersion" : "cursor", out value);
                }
                if (method == "initialize" && !(value is string))
                {
                    return null;
                }
                return method + "|" + (value as string ?? "");
            }
            catch (Exception)
            {
                return null;
            }
        }

        // A successful answer to a message the cache keeps: remember its result for the next time the app is down.
        private static void SaveToCache(Message message, string json)
        {
            string key = message.IsRequest ? CacheKey(message) : null;
            if (key == null)
            {
                return;
            }
            try
            {
                Dictionary<string, object> answer = Json.DeserializeObject(json) as Dictionary<string, object>;
                object result;
                if (answer == null || !answer.TryGetValue("result", out result) || result == null)
                {
                    return;         // an error is not kept
                }
                string text = Json.Serialize(result);
                lock (CacheLock)
                {
                    object old;
                    if (_cache.TryGetValue(key, out old) && (old as string) == text)
                    {
                        return;
                    }
                    _cache[key] = text;
                    Dictionary<string, object> file = new Dictionary<string, object>();
                    file["stamp"] = _cacheStamp;
                    file["answers"] = _cache;
                    string temp = _cachePath + ".tmp";
                    File.WriteAllText(temp, Json.Serialize(file), new UTF8Encoding(false));
                    if (File.Exists(_cachePath))
                    {
                        File.Replace(temp, _cachePath, null);
                    }
                    else
                    {
                        File.Move(temp, _cachePath);
                    }
                }
            }
            catch (Exception ex)
            {
                Log("could not save the answer cache (ignored): " + ex.Message);
            }
        }

        // Read data\mcp-cache.json. Answers saved by another build (an update, or a change to the tools) are dropped.
        private static void LoadCache()
        {
            _cachePath = Path.Combine(_root, "data\\mcp-cache.json");
            _cacheStamp = Stamp(Process.GetCurrentProcess().MainModule.FileName) + "/" + Stamp(Path.Combine(_root, "app\\mcp_server.py"));
            try
            {
                if (!File.Exists(_cachePath))
                {
                    return;
                }
                Dictionary<string, object> file = Json.DeserializeObject(File.ReadAllText(_cachePath, Encoding.UTF8)) as Dictionary<string, object>;
                object stamp;
                object answers;
                if (file == null || !file.TryGetValue("stamp", out stamp) || (stamp as string) != _cacheStamp
                    || !file.TryGetValue("answers", out answers) || !(answers is Dictionary<string, object>))
                {
                    Log("the answer cache belongs to another build; it is filled again when the app runs");
                    return;
                }
                lock (CacheLock)
                {
                    _cache = (Dictionary<string, object>)answers;
                }
            }
            catch (Exception ex)
            {
                Log("could not read the answer cache (ignored): " + ex.Message);
            }
        }

        // A file's size and time of last change, or "-" when it is missing.
        private static string Stamp(string path)
        {
            try
            {
                FileInfo info = new FileInfo(path);
                return info.Exists ? info.Length + ":" + info.LastWriteTimeUtc.Ticks : "-";
            }
            catch (Exception)
            {
                return "-";
            }
        }

        // ---------- the app is gone or lost the session ----------

        // Get the app running again and, if the server uses sessions, a new session. generation is the value
        // _generation had when the failed message was sent: if it has changed, another message already did this.
        private static bool Recover(Message message, int generation, out string error)
        {
            error = null;
            lock (RecoverLock)
            {
                if (!EnsureAppUp("a message could not be delivered"))
                {
                    error = _startError;
                    return false;
                }
                if (generation != _generation)
                {
                    return true;
                }

                bool hadSession;
                lock (StateLock)
                {
                    hadSession = _sessionId != null || _handshakeFromCache;
                    _handshakeFromCache = false;
                    _sessionId = null;
                    _protocolVersion = null;
                }
                if (hadSession && message.Method != "initialize")
                {
                    if (!Reinitialize(out error))
                    {
                        return false;
                    }
                }
                _generation++;
                return true;
            }
        }

        // Repeat the agent's handshake so the new session knows it, without telling the agent.
        private static bool Reinitialize(out string error)
        {
            error = null;
            Message initialize;
            Message initialized;
            lock (StateLock)
            {
                initialize = _initialize;
                initialized = _initialized;
            }
            if (initialize == null)
            {
                return true;        // the agent has not started a session yet: nothing to repeat
            }

            Log("repeating the agent's initialize handshake for the app");
            Outcome outcome = Post(initialize, false, CancellationToken.None, out error);
            if (outcome == Outcome.Ok && initialized != null)
            {
                outcome = Post(initialized, false, CancellationToken.None, out error);
            }
            if (outcome != Outcome.Ok)
            {
                error = "could not start a new session after the app restarted: " + error;
                return false;
            }
            return true;
        }

        // ---------- starting the app ----------

        // True when the app answers. If it does not, start "Comfy Planner.exe --background" from this folder and
        // wait for it. A start that failed a moment ago is not tried again straight away.
        private static bool EnsureAppUp(string reason)
        {
            lock (AppLock)
            {
                if (AppIsUp())
                {
                    return true;
                }
                if (_startFailedAt != default(DateTime) && (DateTime.UtcNow - _startFailedAt).TotalSeconds < RetryAfterFailureSeconds)
                {
                    return false;
                }

                Log("the app is not answering (" + reason + "); starting it");
                string exe = Path.Combine(_root, AppExeName);
                if (!File.Exists(exe))
                {
                    return StartFailed("\"" + AppExeName + "\" was not found next to " + Path.GetFileName(Process.GetCurrentProcess().MainModule.FileName) + " (" + _root + ").");
                }

                try
                {
                    ProcessStartInfo info = new ProcessStartInfo(exe, "--background");
                    info.WorkingDirectory = _root;
                    info.UseShellExecute = true;    // through the shell, so the app does not inherit this program's stdin/stdout
                    Process.Start(info).Dispose();
                }
                catch (Exception ex)
                {
                    return StartFailed("could not start " + AppExeName + ": " + ex.Message);
                }

                // The first start installs the Python packages, which takes minutes. The launcher has the same limits.
                int seconds = Directory.Exists(Path.Combine(_root, ".venv")) ? StartWaitSeconds : FirstStartWaitSeconds;
                Stopwatch clock = Stopwatch.StartNew();
                while (clock.Elapsed.TotalSeconds < seconds)
                {
                    Thread.Sleep(500);
                    if (AppIsUp())
                    {
                        Log("the app is up after " + (int)clock.Elapsed.TotalSeconds + " s");
                        return true;
                    }
                }
                return StartFailed("Comfy Planner was started but did not answer on " + AppUrl + " within " + (seconds / 60) + " minutes. See data\\logs\\app.log in " + _root + ".");
            }
        }

        private static bool StartFailed(string reason)
        {
            _startError = "Comfy Planner is not running and could not be started: " + reason;
            _startFailedAt = DateTime.UtcNow;
            Log(_startError);
            return false;
        }

        // GET /api/health answers {"app":"ok",...}. Slow when ComfyUI is down (about 2 s), hence the 10 s limit.
        private static bool AppIsUp()
        {
            try
            {
                using (HttpResponseMessage response = _probe.GetAsync(AppUrl + "/api/health").GetAwaiter().GetResult())
                {
                    if ((int)response.StatusCode != 200)
                    {
                        return false;
                    }
                    string text = response.Content.ReadAsStringAsync().GetAwaiter().GetResult();
                    return Regex.IsMatch(text, "\"app\"\\s*:\\s*\"ok\"");
                }
            }
            catch (Exception)
            {
                return false;
            }
        }

        // The agent is gone: end the server's session, if there is one. Never starts the app for this.
        private static void DeleteSession()
        {
            string session;
            lock (StateLock)
            {
                session = _sessionId;
            }
            if (session == null)
            {
                return;
            }
            try
            {
                using (HttpRequestMessage request = new HttpRequestMessage(HttpMethod.Delete, McpUrl))
                using (CancellationTokenSource limit = new CancellationTokenSource(3000))
                {
                    request.Headers.TryAddWithoutValidation("Mcp-Session-Id", session);
                    request.Headers.ConnectionClose = true;
                    _probe.SendAsync(request, limit.Token).GetAwaiter().GetResult().Dispose();
                }
                Log("session deleted");
            }
            catch (Exception ex)
            {
                Log("could not delete the session (ignored): " + ex.Message);
            }
        }

        // ---------- stdin / stdout / log helpers ----------

        private static Message Parse(string line)
        {
            Message message = new Message();
            message.Line = line;
            try
            {
                Dictionary<string, object> body = Json.DeserializeObject(line) as Dictionary<string, object>;
                if (body != null)
                {
                    object method;
                    if (body.TryGetValue("method", out method))
                    {
                        message.Method = method as string;
                    }
                    object id;
                    if (body.TryGetValue("id", out id) && id != null)
                    {
                        message.IdJson = Json.Serialize(id);
                    }
                }
            }
            catch (Exception)
            {
                // Not JSON we can read (or a batch): it is passed on as it is.
            }
            return message;
        }

        private static void WriteError(Message message, string text)
        {
            WriteLine("{\"jsonrpc\":\"2.0\",\"id\":" + message.IdJson + ",\"error\":{\"code\":-32603,\"message\":" + Json.Serialize(text) + "}}");
            message.Replied = true;
        }

        // Several threads write answers: one whole line at a time.
        private static void WriteLine(string json)
        {
            lock (OutLock)
            {
                try
                {
                    _stdout.Write(json + "\n");
                }
                catch (IOException)
                {
                    // The agent has gone away and closed the pipe.
                    Log("stdout is closed; exiting");
                    Environment.Exit(0);
                }
            }
        }

        // A protocol message must be one line. JSON strings never hold a raw line break, so every line break
        // outside a string is only layout and can go.
        private static string OneLine(string json)
        {
            if (json.IndexOf('\n') < 0 && json.IndexOf('\r') < 0)
            {
                return json;
            }
            StringBuilder result = new StringBuilder(json.Length);
            bool inString = false;
            bool escaped = false;
            foreach (char c in json)
            {
                if (inString)
                {
                    result.Append(c);
                    if (escaped)
                    {
                        escaped = false;
                    }
                    else if (c == '\\')
                    {
                        escaped = true;
                    }
                    else if (c == '"')
                    {
                        inString = false;
                    }
                }
                else if (c == '\n' || c == '\r')
                {
                    continue;
                }
                else
                {
                    result.Append(c);
                    if (c == '"')
                    {
                        inString = true;
                    }
                }
            }
            return result.ToString();
        }

        private static string Describe(Message message)
        {
            return (message.Method ?? "response") + (message.IdJson == null ? "" : " #" + message.IdJson);
        }

        private static string First(IEnumerable<string> values)
        {
            foreach (string value in values)
            {
                return value;
            }
            return null;
        }

        private static string Shorten(string text)
        {
            if (text == null)
            {
                return "";
            }
            text = text.Trim();
            return text.Length > 300 ? text.Substring(0, 300) + "..." : text;
        }

        private static Exception Innermost(Exception ex)
        {
            while (ex.InnerException != null)
            {
                ex = ex.InnerException;
            }
            return ex;
        }

        // True when the connection itself could not be made (nothing listens on the port): the request was not sent.
        private static bool IsConnectFailure(Exception ex)
        {
            for (Exception e = ex; e != null; e = e.InnerException)
            {
                WebException web = e as WebException;
                if (web != null && web.Status == WebExceptionStatus.ConnectFailure)
                {
                    return true;
                }
            }
            return false;
        }

        // To stderr and to data\logs\mcp-bridge.log. Never throws: logging must not break the bridge.
        private static void Log(string text)
        {
            string line = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "  " + text;
            try
            {
                Console.Error.WriteLine("comfy-planner-mcp: " + line);
            }
            catch (Exception)
            {
            }

            lock (LogLock)
            {
                try
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(_logPath));
                    RotateLog();
                    using (FileStream file = new FileStream(_logPath, FileMode.Append, FileAccess.Write, FileShare.ReadWrite))
                    {
                        byte[] bytes = new UTF8Encoding(false).GetBytes(line + Environment.NewLine);
                        file.Write(bytes, 0, bytes.Length);
                    }
                }
                catch (Exception)
                {
                }
            }
        }

        // The same scheme as the launcher's app.log: at LogCapBytes the file becomes .1, older copies move up,
        // the oldest (.3) is deleted.
        private static void RotateLog()
        {
            FileInfo file = new FileInfo(_logPath);
            if (!file.Exists || file.Length < LogCapBytes)
            {
                return;
            }
            try
            {
                for (int n = 3; n >= 1; n--)
                {
                    string from = n == 1 ? _logPath : _logPath + "." + (n - 1);
                    string to = _logPath + "." + n;
                    if (File.Exists(from))
                    {
                        File.Delete(to);
                        File.Move(from, to);
                    }
                }
            }
            catch (Exception)
            {
                // Another bridge has the file open: keep appending to the big one this time.
            }
        }
    }
}
