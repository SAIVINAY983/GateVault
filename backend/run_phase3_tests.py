"""
High-performance benchmark test runner for GateVault RAG Phase 3.
Optimized for resource-constrained systems (8 GB RAM, Intel Core i5).
Measures model warmup time, per-test execution time, memory, and mandatory test requirements.
"""

import os
import sys
import time
import gc
import unittest

# Setup Django environment
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'backend.settings')
os.environ['TESTING'] = 'True'
import django
django.setup()

from django.test.runner import DiscoverRunner
from rag_assistant.services.embedding_service import EmbeddingService


class TimedTestResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.test_timings = []
        self._current_test_start = 0

    def startTest(self, test):
        self._current_test_start = time.perf_counter()
        super().startTest(test)
        self.stream.flush()

    def addSuccess(self, test):
        elapsed = time.perf_counter() - self._current_test_start
        self.test_timings.append((test.id(), 'PASS', elapsed))
        super().addSuccess(test)
        self.stream.flush()

    def addError(self, test, err):
        elapsed = time.perf_counter() - self._current_test_start
        self.test_timings.append((test.id(), 'ERROR', elapsed))
        super().addError(test, err)
        self.stream.flush()

    def addFailure(self, test, err):
        elapsed = time.perf_counter() - self._current_test_start
        self.test_timings.append((test.id(), 'FAIL', elapsed))
        super().addFailure(test, err)
        self.stream.flush()


class TimedTestRunner(DiscoverRunner):
    def get_resultclass(self):
        return TimedTestResult


def run_benchmark():
    print("=" * 75)
    print(" GATEVAULT RAG - PHASE 3 OPTIMIZED TEST RUNNER & BENCHMARK")
    print(" System: 8 GB RAM / Intel Core i5 Architecture Optimization Mode")
    print("=" * 75)

    # 1. Benchmark Model Warmup / Loading time (Requirement 2 & 3)
    print("\n[Step 1/3] Benchmarking SentenceTransformer Model Initialization...")
    t0 = time.perf_counter()
    model = EmbeddingService.get_model()
    model_load_time = round(time.perf_counter() - t0, 3)
    print(f" -> Model Name: '{EmbeddingService.MODEL_NAME}'")
    print(f" -> Warmup/Loading Time: {model_load_time:.3f} seconds (Cached singleton in memory)")
    print(f" -> Device: CPU, Expected Dimension: {EmbeddingService.EXPECTED_DIMENSION}")

    # 2. Run Test Suite Sequentially
    print("\n[Step 2/3] Executing Phase 3 Test Suite...")
    runner = TimedTestRunner(verbosity=1, interactive=False, keepdb=False)
    
    test_labels = [
        'rag_assistant.tests.EmbeddingModelWarmupAndUnitTestCase',
        'rag_assistant.tests.ChromaDBVectorStoreTestCase',
        'rag_assistant.tests.SemanticRetrievalSecurityTestCase',
        'rag_assistant.tests.SynchronizationAndReconciliationTestCase',
        'rag_assistant.tests.FailedEmbeddingRecoveryTestCase',
        'rag_assistant.tests.Phase3APITestCase',
        'rag_assistant.tests.RealEmbeddingModelEndToEndIntegrationTestCase',
    ]

    t_suite_start = time.perf_counter()
    suite = runner.build_suite(test_labels)
    old_config = runner.setup_databases()
    
    # Run tests using custom timed runner
    suite_runner = unittest.TextTestRunner(
        verbosity=1,
        resultclass=TimedTestResult,
        stream=sys.stdout
    )
    result = suite_runner.run(suite)
    runner.teardown_databases(old_config)
    total_suite_time = round(time.perf_counter() - t_suite_start, 3)

    # 3. Report Results and Timing Breakdown
    print("\n" + "=" * 75)
    print(" PHASE 3 TEST EXECUTION & TIMING REPORT")
    print("=" * 75)
    print(f"{'Test Method':<60} | {'Status':<6} | {'Time (s)':<8}")
    print("-" * 75)

    sorted_timings = sorted(result.test_timings, key=lambda x: x[2], reverse=True)
    for test_id, status_str, duration in result.test_timings:
        short_name = test_id.split('.')[-2] + '.' + test_id.split('.')[-1]
        print(f"{short_name:<60} | {status_str:<6} | {duration:.4f}s")

    print("-" * 75)
    print(f"\n[Summary]")
    print(f" -> Total Tests Run: {result.testsRun}")
    print(f" -> Total Passed: {result.testsRun - len(result.failures) - len(result.errors)}")
    print(f" -> Failures: {len(result.failures)}, Errors: {len(result.errors)}")
    print(f" -> Model Warmup Time: {model_load_time:.3f}s")
    print(f" -> Total Test Suite Execution Time: {total_suite_time:.3f}s")

    print("\n[Slowest Tests (Top 5)]")
    for test_id, status_str, duration in sorted_timings[:5]:
        short_name = test_id.split('.')[-2] + '.' + test_id.split('.')[-1]
        print(f" * {short_name}: {duration:.4f}s ({status_str})")

    # Final garbage collection
    gc.collect()

    if result.wasSuccessful():
        print("\nAll Phase 3 ChromaDB and Embedding tests PASSED successfully!")
        return 0
    else:
        print("\nSome tests failed. Review output above.")
        return 1


if __name__ == '__main__':
    exit_code = run_benchmark()
    sys.exit(exit_code)
