"""Run the slow dictionary integration cases alongside the rest of discovery."""
from concurrent.futures import ProcessPoolExecutor
import io
import sys
import unittest


class Loader(unittest.TestLoader):
    dictionary = None

    def loadTestsFromModule(self, module, *args, **kwargs):
        tests = super().loadTestsFromModule(module, *args, **kwargs)
        if module.__name__ == "test_helper":
            self.dictionary = tests
            return self.suiteClass()
        return tests


def run(suite):
    log = io.StringIO()
    result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    return result.testsRun > 0 and result.wasSuccessful(), log.getvalue()


if __name__ == "__main__":
    loader = Loader()
    rest = loader.discover("tests", pattern="test_*.py")
    # Keep whole suites intact, including module/class fixtures and subtests.
    with ProcessPoolExecutor(max_workers=1) as worker:
        dictionary = worker.submit(run, loader.dictionary) if loader.dictionary else None
        results = [run(rest)]
        if dictionary:
            results.append(dictionary.result())
    for _, log in results:
        print(log, file=sys.stderr, end="")
    if dictionary is None:
        sys.exit("Dictionary test module was not discovered")
    sys.exit(0 if all(ok for ok, _ in results) else 1)
