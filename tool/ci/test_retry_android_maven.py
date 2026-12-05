"""GitHub-only regressions for the real Android Maven retry runner."""
from __future__ import annotations

import io
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

if os.environ.get("GITHUB_ACTIONS") != "true":
    raise RuntimeError("cloud-only: Android Maven retry regressions run in GitHub Actions")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import retry_android_maven as retry


MAVEN_FAILURE = (
    b"FAILURE: Build failed with an exception.\n\n"
    b"* What went wrong:\n"
    b"Execution failed for task ':app:testDebugUnitTest'.\n"
    b"> Could not resolve all files for configuration ':app:debugUnitTestRuntimeClasspath'.\n"
    b"   > Could not download nativeruntime-dist-compat-1.0.18.jar "
    b"(org.robolectric:nativeruntime-dist-compat:1.0.18)\n"
    b"      > Could not get resource 'https://repo.maven.apache.org/maven2/org/robolectric/"
    b"nativeruntime-dist-compat/1.0.18/nativeruntime-dist-compat-1.0.18.jar'.\n"
    b"         > Could not GET 'https://repo.maven.apache.org/maven2/org/robolectric/"
    b"nativeruntime-dist-compat/1.0.18/nativeruntime-dist-compat-1.0.18.jar'. "
    b"Received status code 429 from server: Too Many Requests\n\n"
    b"* Try:\n> Run with --stacktrace option to get the stack trace.\n"
    b"BUILD FAILED in 1m 2s\n"
)


class FakeProcess:
    def __init__(self, output: bytes, result: int) -> None:
        self.stdout = io.BytesIO(output)
        self.wait = mock.Mock(return_value=result)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.stdout.close()


class AndroidMavenRetryTests(unittest.TestCase):
    def run_attempts(self, attempts, command=None):
        processes = [
            FakeProcess(output, result) if isinstance(output, bytes) else output
            for output, result in attempts
        ]
        output = io.BytesIO()
        stream = io.TextIOWrapper(output, encoding="utf-8", write_through=True)
        stderr = io.StringIO()
        try:
            with mock.patch.object(retry.subprocess, "Popen", side_effect=processes) as popen, \
                    mock.patch.object(retry.time, "sleep") as sleep, \
                    mock.patch.object(retry.sys, "stdout", stream), \
                    mock.patch.object(retry.sys, "stderr", stderr):
                result = retry.run_android_command(
                    ["./gradlew", "--no-daemon", ":app:testDebugUnitTest"]
                    if command is None else command
                )
            return result, popen, sleep, output.getvalue(), stderr.getvalue()
        finally:
            stream.close()

    def test_success_runs_once_and_streams_original_bytes(self):
        original = b"Android output \xff\nBUILD SUCCESSFUL\n"
        result, popen, sleep, output, _ = self.run_attempts([(original, 0)])
        self.assertEqual(result, 0)
        self.assertEqual(output, original)
        self.assertEqual(popen.call_count, 1)
        sleep.assert_not_called()

    def test_maven_429_recovers_without_changing_the_command(self):
        command = ["flutter", "build", "apk", "--release", "--no-pub"]
        result, popen, sleep, output, _ = self.run_attempts(
            [(MAVEN_FAILURE, 1), (b"BUILD SUCCESSFUL\n", 0)], command
        )
        self.assertEqual(result, 0)
        self.assertEqual(popen.call_args_list, [
            mock.call(command, stdout=retry.subprocess.PIPE, stderr=retry.subprocess.STDOUT),
            mock.call(command, stdout=retry.subprocess.PIPE, stderr=retry.subprocess.STDOUT),
        ])
        sleep.assert_called_once_with(retry.BACKOFF_SECONDS[0])
        self.assertIn(MAVEN_FAILURE, output)
        self.assertIn(f"attempt 2/{retry.MAX_ATTEMPTS}".encode(), output)
        self.assertTrue(output.endswith(b"BUILD SUCCESSFUL\n"))

    def test_maven_429_exhausts_the_bounded_budget_and_returns_last_exit(self):
        attempts = [
            (MAVEN_FAILURE, 100 + index)
            for index in range(retry.MAX_ATTEMPTS)
        ]
        result, popen, sleep, _, _ = self.run_attempts(attempts)
        self.assertEqual(result, 100 + retry.MAX_ATTEMPTS - 1)
        self.assertEqual(popen.call_count, retry.MAX_ATTEMPTS)
        self.assertEqual(
            sleep.call_args_list,
            [mock.call(delay) for delay in retry.BACKOFF_SECONDS],
        )

    def test_configuration_artifact_head_and_crlf_failure_is_recognized(self):
        output = MAVEN_FAILURE.replace(b"all files", b"all artifacts")
        output = output.replace(b"Could not GET", b"Could not HEAD")
        output = output.replace(b".jar", b".pom").replace(b"\n", b"\r\n")
        result, popen, sleep, _, _ = self.run_attempts([(output, 1), (b"ok\n", 0)])
        self.assertEqual(result, 0)
        self.assertEqual(popen.call_count, 2)
        sleep.assert_called_once_with(retry.BACKOFF_SECONDS[0])

    def test_success_does_not_retry_even_when_output_contains_a_maven_failure(self):
        result, popen, sleep, _, _ = self.run_attempts([(MAVEN_FAILURE, 0)])
        self.assertEqual(result, 0)
        self.assertEqual(popen.call_count, 1)
        sleep.assert_not_called()

    def test_other_network_compiler_and_test_failures_do_not_retry(self):
        failures = [
            MAVEN_FAILURE.replace(b"429 from server: Too Many Requests",
                                  b"503 from server: Service Unavailable"),
            MAVEN_FAILURE.replace(b"repo.maven.apache.org/maven2", b"example.test/maven2"),
            b"* What went wrong:\nExecution failed for task ':app:compileDebugKotlin'.\n"
            b"> Compilation error in Error429.kt:429: source says HTTP 429\n",
            b"* What went wrong:\nExecution failed for task ':app:testDebugUnitTest'.\n"
            b"> There were failing tests. AssertionError: expected 429 Too Many Requests\n",
            MAVEN_FAILURE.replace(b"Received status code 429 from server: Too Many Requests",
                                  b"Connection timed out"),
            MAVEN_FAILURE.split(b"* What went wrong:\n", 1)[1],
        ]
        for output in failures:
            with self.subTest(output=output):
                result, popen, sleep, actual, _ = self.run_attempts([(output, 7)])
                self.assertEqual(result, 7)
                self.assertEqual(actual, output)
                self.assertEqual(popen.call_count, 1)
                sleep.assert_not_called()

    def test_prior_attempt_maven_marker_cannot_retry_a_later_compiler_failure(self):
        unrelated = (
            b"* What went wrong:\nExecution failed for task ':app:compileDebugKotlin'.\n"
            b"> Compilation error. See log for more details\n"
        )
        result, popen, sleep, _, _ = self.run_attempts(
            [(MAVEN_FAILURE, 1), (unrelated, 9)]
        )
        self.assertEqual(result, 9)
        self.assertEqual(popen.call_count, 2)
        sleep.assert_called_once_with(retry.BACKOFF_SECONDS[0])

    def test_later_test_failure_blocks_earlier_maven_diagnostics(self):
        output = MAVEN_FAILURE + (
            b"* What went wrong:\nExecution failed for task ':app:testDebugUnitTest'.\n"
            b"> There were failing tests.\n"
        )
        result, popen, sleep, _, _ = self.run_attempts([(output, 8)])
        self.assertEqual(result, 8)
        self.assertEqual(popen.call_count, 1)
        sleep.assert_not_called()

    def test_mixed_compiler_or_test_cause_in_same_failure_block_does_not_retry(self):
        for hard_failure in (
            b"> Compilation error. See log for more details\n",
            b"> Compilation failed; see the compiler output below.\n",
            b"> There were failing tests. See the report.\n",
        ):
            with self.subTest(hard_failure=hard_failure):
                output = MAVEN_FAILURE.replace(b"* Try:\n", hard_failure + b"* Try:\n")
                result, popen, sleep, _, _ = self.run_attempts([(output, 5)])
                self.assertEqual(result, 5)
                self.assertEqual(popen.call_count, 1)
                sleep.assert_not_called()

    def test_earlier_compiler_or_test_failure_blocks_a_later_network_retry(self):
        for hard_failure in (b"> Compilation error.\n", b"> There were failing tests.\n"):
            with self.subTest(hard_failure=hard_failure):
                output = (
                    b"* What went wrong:\nExecution failed for task ':app:hardFailure'.\n"
                    + hard_failure + b"* Try:\n> Run with --stacktrace.\n" + MAVEN_FAILURE
                )
                result, popen, sleep, _, _ = self.run_attempts([(output, 4)])
                self.assertEqual(result, 4)
                self.assertEqual(popen.call_count, 1)
                sleep.assert_not_called()

    def test_compiler_words_outside_actual_failure_causes_do_not_block_retry(self):
        output = b"Warning: Compilation error is a sample message; There were failing tests.\n"
        output += MAVEN_FAILURE
        result, popen, sleep, _, _ = self.run_attempts([(output, 1), (b"ok\n", 0)])
        self.assertEqual(result, 0)
        self.assertEqual(popen.call_count, 2)
        sleep.assert_called_once_with(retry.BACKOFF_SECONDS[0])

    def test_large_output_streams_in_full_with_a_bounded_classifier(self):
        sizes = []

        class ObservedTail(retry._FailureTail):
            def append(self, chunk):
                super().append(chunk)
                sizes.append(len(self.data))

        original = b"x" * (retry.CLASSIFIER_LIMIT * 3) + b"\n" + MAVEN_FAILURE
        with mock.patch.object(retry, "_FailureTail", ObservedTail):
            result, popen, _, output, _ = self.run_attempts(
                [(original, 1), (b"ok\n", 0)]
            )
        self.assertEqual(result, 0)
        self.assertEqual(popen.call_count, 2)
        self.assertTrue(output.startswith(original))
        self.assertEqual(max(sizes), retry.CLASSIFIER_LIMIT)

    def test_oversized_failure_without_retained_context_does_not_retry(self):
        output = MAVEN_FAILURE + b"x" * (retry.CLASSIFIER_LIMIT + 1)
        result, popen, sleep, actual, _ = self.run_attempts([(output, 6)])
        self.assertEqual(result, 6)
        self.assertEqual(popen.call_count, 1)
        self.assertEqual(actual, output)
        sleep.assert_not_called()

    def test_truncated_earlier_hard_failure_cannot_authorize_later_network_retry(self):
        output = (
            b"* What went wrong:\nExecution failed for task ':app:compileDebugKotlin'.\n"
            b"> Compilation error.\n* Try:\n"
            + b"x" * (retry.CLASSIFIER_LIMIT + 1) + b"\n" + MAVEN_FAILURE
        )
        result, popen, sleep, actual, _ = self.run_attempts([(output, 5)])
        self.assertEqual(result, 5)
        self.assertEqual(popen.call_count, 1)
        self.assertEqual(actual, output)
        sleep.assert_not_called()

    def test_launch_error_returns_127_without_retrying(self):
        result, popen, sleep, _, stderr = self.run_attempts([(FileNotFoundError(), None)])
        self.assertEqual(result, 127)
        self.assertEqual(popen.call_count, 1)
        self.assertIn("FileNotFoundError", stderr)
        sleep.assert_not_called()

    def test_launch_error_after_maven_failure_stops_immediately(self):
        result, popen, sleep, _, _ = self.run_attempts(
            [(MAVEN_FAILURE, 1), (PermissionError(), None)]
        )
        self.assertEqual(result, 127)
        self.assertEqual(popen.call_count, 2)
        sleep.assert_called_once_with(retry.BACKOFF_SECONDS[0])

    def test_argv_cwd_and_environment_are_inherited_without_a_shell(self):
        command = ["./gradlew", "--no-daemon", "-Pvalue=space and ;$(literal)"]
        cwd = os.getcwd()
        environment = dict(os.environ)
        result, popen, sleep, _, _ = self.run_attempts([(b"ok\n", 0)], tuple(command))
        self.assertEqual(result, 0)
        popen.assert_called_once_with(
            command, stdout=retry.subprocess.PIPE, stderr=retry.subprocess.STDOUT
        )
        self.assertEqual(os.getcwd(), cwd)
        self.assertEqual(dict(os.environ), environment)
        sleep.assert_not_called()

    def test_cloud_guard_prevents_process_creation(self):
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "false"}), \
                mock.patch.object(retry.subprocess, "Popen") as popen, \
                self.assertRaisesRegex(SystemExit, "cloud-only"):
            retry.run_android_command(["./gradlew"])
        popen.assert_not_called()

    def test_cli_forwards_exact_argv_and_exit_status(self):
        command = ["./gradlew", "--no-daemon", "-Pname=two words", ":app:testDebugUnitTest"]
        with mock.patch.object(retry, "run_android_command", return_value=23) as run, \
                self.assertRaises(SystemExit) as raised:
            retry.main(["--", *command])
        self.assertEqual(raised.exception.code, 23)
        run.assert_called_once_with(command)


if __name__ == "__main__":
    unittest.main()
