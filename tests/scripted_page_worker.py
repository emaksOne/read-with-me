"""The real conversion process, with what a test needs to see and to control:

    python scripted_page_worker.py <directory> <converter version>

Every page it starts is added to <directory>/log. It waits while <directory>/hold exists,
the process ends abruptly on a page whose number is a file name in <directory>/crash, and
never finishes one in <directory>/hang.
"""

import os
import sys
import time
from pathlib import Path

from read_with_me.text_mode.converter import ConvertedPage, Converter
from read_with_me.text_mode.worker import serve

DIRECTORY = Path(sys.argv[1])


class ScriptedConverter(Converter):
    def convert(self, number: int) -> ConvertedPage:
        with (DIRECTORY / "log").open("a") as log:
            log.write(f"{number}\n")
        while (DIRECTORY / "hold").exists():
            time.sleep(0.005)
        if (DIRECTORY / "crash" / str(number)).exists():
            os._exit(1)
        while (DIRECTORY / "hang" / str(number)).exists():
            time.sleep(0.05)
        return super().convert(number)


if __name__ == "__main__":
    ScriptedConverter.version = int(sys.argv[2])
    serve(ScriptedConverter)
