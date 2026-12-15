using System;
using System.IO;
using PlaytestTriage.Capture;
using UnityEditor.SceneManagement;
using UnityEngine;

public static class PlaytestTriageUnityCheck
{
    public static void Run()
    {
        string output = Environment.GetEnvironmentVariable("PLAYTEST_CAPTURE_DIR");
        if (string.IsNullOrWhiteSpace(output))
            throw new InvalidOperationException("Set PLAYTEST_CAPTURE_DIR before running the smoke test.");

        string scene = Environment.GetEnvironmentVariable("PLAYTEST_SCENE");
        if (!string.IsNullOrWhiteSpace(scene))
            EditorSceneManager.OpenScene(scene);

        var root = new GameObject("PlaytestCaptureCheck");
        try
        {
            var capture = root.AddComponent<PlaytestCapture>();
            capture.BeginCapture("collector-smoke", "smoke-a");
            for (int i = 0; i < 3; i++)
                LogControlledFailure();
            string failingRun = capture.FinishCapture(output);

            capture.BeginCapture("collector-smoke", "smoke-b");
            string cleanRun = capture.FinishCapture(output);
            if (!File.ReadAllText(failingRun).Contains("Intentional smoke-test exception"))
                throw new InvalidOperationException("The Unity log callback did not capture the smoke-test exception.");
            if (!File.ReadAllText(cleanRun).Contains("\"events\":[]"))
                throw new InvalidOperationException("The clean comparison run contains an unexpected error.");
            Debug.Log("Playtest capture verified. Controlled runs exported to " + output);
        }
        finally
        {
            UnityEngine.Object.DestroyImmediate(root);
        }
    }

    private static void LogControlledFailure()
    {
        try
        {
            throw new InvalidOperationException("Intentional smoke-test exception");
        }
        catch (InvalidOperationException error)
        {
            Debug.LogException(error);
        }
    }
}
