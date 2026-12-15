using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using UnityEngine;
using UnityEngine.Networking;
using UnityEngine.SceneManagement;

namespace PlaytestTriage.Capture
{
    [DisallowMultipleComponent]
    public sealed class PlaytestCapture : MonoBehaviour
    {
        private const int MaxEvents = 128;

        [SerializeField] private bool captureOnEnable = true;
        [SerializeField] private string projectId = "";
        [SerializeField] private string scenarioId = "";
        [SerializeField] private string uploadUrl = "";
        private Run current;

        [Serializable]
        private sealed class Run
        {
            public string id;
            public string project;
            public string scenario;
            public string build;
            public string platform;
            public string source;
            public int dropped_events;
            public List<LogEvent> events = new List<LogEvent>();
        }

        [Serializable]
        private sealed class LogEvent
        {
            public string kind;
            public string message;
            public string stack_trace;
        }

        private void OnEnable()
        {
            if (captureOnEnable && Application.isPlaying)
                BeginCapture();
        }

        private void OnDisable()
        {
            Application.logMessageReceived -= CaptureLog;
            current = null;
        }

        public void BeginCapture(string scenarioOverride = null, string buildOverride = null)
        {
            if (current != null)
                throw new InvalidOperationException("Finish the previous playtest run before starting a new one.");

            current = new Run
            {
                id = Guid.NewGuid().ToString(),
                project = Slug(NonEmpty(projectId, Application.productName).Replace('+', '-'), "unity", 64),
                scenario = Clip(NonEmpty(scenarioOverride, NonEmpty(scenarioId, SceneManager.GetActiveScene().name), "manual"), 96),
                build = Slug(buildOverride, Application.version, 40),
                platform = Application.platform.ToString(),
                source = Application.isEditor ? "editor" : "player",
            };
            Application.logMessageReceived += CaptureLog;
        }

        private void CaptureLog(string message, string stackTrace, LogType logType)
        {
            if (current == null || (logType != LogType.Error && logType != LogType.Exception && logType != LogType.Assert))
                return;
            if (current.events.Count >= MaxEvents)
            {
                current.dropped_events++;
                return;
            }
            current.events.Add(new LogEvent
            {
                kind = logType.ToString(),
                message = Clip(NonEmpty(message, logType.ToString()), 1200),
                stack_trace = Clip(stackTrace, 6000),
            });
        }

        public string FinishCapture(string exportDirectory = null)
        {
            if (current == null)
                throw new InvalidOperationException("Start a playtest run before exporting it.");

            string directory = NonEmpty(exportDirectory, Path.Combine(Application.persistentDataPath, "PlaytestTriage"));
            Directory.CreateDirectory(directory);
            string path = Path.Combine(directory, "run-" + current.id + ".json");
            string json = JsonUtility.ToJson(current);
            File.WriteAllText(path, json, new UTF8Encoding(false));
            Application.logMessageReceived -= CaptureLog;
            current = null;
            if (Application.isPlaying && isActiveAndEnabled && !string.IsNullOrWhiteSpace(uploadUrl))
                StartCoroutine(Upload(json));
            return path;
        }

        [ContextMenu("Begin playtest capture")]
        private void BeginFromInspector() => BeginCapture();

        [ContextMenu("Finish and export playtest capture")]
        public void FinishFromInspector()
        {
            string path = FinishCapture();
            Debug.Log("Playtest report saved: " + path);
        }

        private IEnumerator Upload(string json)
        {
            using (var request = new UnityWebRequest(uploadUrl, UnityWebRequest.kHttpVerbPOST))
            {
                request.uploadHandler = new UploadHandlerRaw(Encoding.UTF8.GetBytes(json));
                request.downloadHandler = new DownloadHandlerBuffer();
                request.SetRequestHeader("Content-Type", "application/json");
                request.timeout = 10;
                yield return request.SendWebRequest();
                if (request.result != UnityWebRequest.Result.Success)
                    Debug.LogWarning("Playtest upload failed. The report can still be imported from the exported JSON file.");
            }
        }

        private static string Clip(string value, int limit) =>
            string.IsNullOrEmpty(value) ? "" : value.Substring(0, Math.Min(value.Length, limit));

        private static string NonEmpty(string value, string fallback, string last = "") =>
            !string.IsNullOrWhiteSpace(value) ? value.Trim() : (!string.IsNullOrWhiteSpace(fallback) ? fallback.Trim() : last);

        private static string Slug(string value, string fallback, int maxLength)
        {
            string slug = Regex.Replace(NonEmpty(value, fallback, "unity"), "[^a-zA-Z0-9_.+-]+", "-").Trim('.', '-', '_', '+');
            return Clip(NonEmpty(slug, "unity"), maxLength);
        }
    }
}
