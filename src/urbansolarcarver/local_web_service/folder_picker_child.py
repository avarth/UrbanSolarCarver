"""Program that shows the folder picker in a process of its own.

folder_picker.py gives the reason and starts the program with this command::

    python -I -X utf8 folder_picker_child.py <initial folder>

It runs as a script and not as a part of the package, so relative imports fail
here. It imports only the standard library.

The exit code gives the result:

- `EXIT_CHOSEN`: the output is {"folder": "<path>"} as JSON. JSON keeps letters
  outside ASCII intact, whatever the encoding of the console is.
- `EXIT_CANCELLED`: the user has cancelled.
- `EXIT_UNAVAILABLE`: the error output gives the reason.
"""
import json
import sys

EXIT_CHOSEN = 0
EXIT_CANCELLED = 10
EXIT_UNAVAILABLE = 11
DIALOG_TITLE = "Choose the projects folder"


class PickerUnavailable(Exception):
    """Error for a missing tkinter or a missing display."""


def choose_folder_in_this_process(initial_folder: str) -> str | None:
    """Show the folder picker above all other windows.

    Returns
    -------
    str or None
        Path of the folder. None if the user cancels.

    Raises
    ------
    PickerUnavailable
    """
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError as error:
        raise PickerUnavailable("tkinter is not installed with this Python.") from error
    try:
        root = tkinter.Tk()
    except tkinter.TclError as error:
        raise PickerUnavailable(f"There is no display to show the folder picker on: {error}") from error
    try:
        root.withdraw()
        root.attributes("-topmost", True)
        chosen = filedialog.askdirectory(parent=root, initialdir=initial_folder, title=DIALOG_TITLE, mustexist=False)
    finally:
        root.destroy()
    # After a cancel, `chosen` is "", or an empty tuple on some systems.
    return str(chosen) if chosen else None


def main(arguments: list[str]) -> int:
    if len(arguments) != 1:
        sys.stderr.write("Usage: folder_picker_child.py <initial folder>\n")
        return EXIT_UNAVAILABLE
    try:
        chosen = choose_folder_in_this_process(arguments[0])
    except PickerUnavailable as error:
        sys.stderr.write(str(error))
        return EXIT_UNAVAILABLE
    except Exception as error:
        # The start screen shows this text, so it is one line and no traceback.
        sys.stderr.write(f"The folder picker failed: {error}")
        return EXIT_UNAVAILABLE
    if chosen is None:
        return EXIT_CANCELLED
    sys.stdout.write(json.dumps({"folder": chosen}))
    return EXIT_CHOSEN


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
