# Code comment guidelines for LLMs

Follow these rules when you write, edit or review comments in code. The examples use Python. Sections 1 to 5 apply to any language.

Two terms are used throughout:

- **Comment**: a note for people who read or change the code. In Python it starts with `#`.
- **Docstring**: the description text at the top of a module, class or function. It is for people who use the code without reading its body.

## 1. Order of authority

When two rules conflict, follow the first one that applies:

1. The user's instructions in the current task.
2. The project's written rules and linter settings.
3. The style already used in the file.
4. This document.

Do not convert a file from one docstring format to another unless the user asks.

## 2. Decide whether a comment is needed

First try to make the code clear without a comment. Within code you are already changing, a better name or a named constant is often enough. Do not refactor other code only to avoid a comment.

Write a comment when the reader needs a fact that the code cannot show:

- **Reason**: why this approach was chosen over the obvious one.
- **Constraint**: a limit set by an external system, a law, a data source or a library bug.
- **Assumption**: what must be true about the input for the result to be correct.
- **Unit or meaning**: metres or feet, a coordinate system, what a missing value stands for.
- **Source**: the paper, standard or dataset behind a formula or constant.
- **Danger**: what breaks if someone reorders, removes or simplifies the line.

Do not write a comment that:

- Repeats what the code says.
- Explains standard language features.
- Announces a visible step, such as `# Loop over rows`.
- Keeps old code by commenting it out. Version control stores old code.

```python
# Bad: repeats the code.
# Multiply the area by 0.85.
net_area = gross_area * 0.85

# Good: gives the reason and the condition.
# The survey reports gross area. The 0.85 factor removes walls and
# shafts. It was measured on apartment blocks only.
net_area = gross_area * 0.85
```

## 3. Never invent a reason

A false explanation is worse than no explanation, because readers will trust it.

- State a reason only if it appears in the code, the tests, the project's documents, the version history or the user's messages.
- Do not guess the origin of a constant. Do not invent a citation, link or issue number.
- If the reason matters and you cannot find it, tell the user in your reply. Do not hide the guess behind words such as "probably" in the comment.
- If the user wants the gap marked in the code, state only what is known: `# The source of this threshold is not documented.`

## 4. Describe the code as it is now

A comment is read by someone who has not seen your conversation or the previous version of the code. Do not mention either one. The history of a change belongs in the commit message.

Avoid words that only make sense next to the old version: "now", "new", "no longer", "updated", "fixed", "improved", "instead of the old" and "as requested".

```python
# Bad: describes the edit.
# Fixed: now uses the median instead of the mean, as requested.
typical_rent = rents.median()

# Good: describes the code.
# The median is used because a few luxury listings distort the mean.
typical_rent = rents.median()
```

History is allowed when it still affects the reader. Example: `# Files exported before 2019 store dates as text.`

## 5. Update comments when code changes

Treat comments as part of the code. A code change is not finished while a nearby comment is false.

**Before the edit**, read the comments and the docstring that cover the code you will change. They may contain a constraint that your edit must respect.

**After the edit**, check each of these places:

1. Comments on the changed lines and in the same block.
2. The docstring of the changed function: parameters, defaults, types, units, return value, exceptions and examples.
3. The docstrings of the class and module, if they describe the changed behaviour.
4. Comments and documents elsewhere that mention a renamed or removed item. Search for the old name.

**For each existing comment**, choose one action:

| Situation | Action |
|---|---|
| Still true and useful | Leave it exactly as it is. |
| False because of your edit | Correct it. |
| Describes code that you removed | Remove it. If it holds a constraint that still applies, move it to the relevant line. |
| Contradicted by code that you did not change | Do not choose a side. Either one may be the bug. Report it to the user. |
| True but badly worded and outside your task | Leave it. |
| You do not understand it | Leave it and tell the user. |

Keep the edit small. Do not reword, reflow or translate comments that your task does not touch. If the task is only about comments, do not change any executable code.

**Never remove or alter these unless the task requires it**, because tools or lawyers depend on them:

- Licence and copyright headers.
- First-line markers such as `#!/usr/bin/env python3` and encoding declarations.
- Tool instructions such as `# noqa`, `# type: ignore`, `# fmt: off` and `# pragma: no cover`.
- Cell markers such as `# %%`.

## 6. Language

These rules borrow from ASD-STE100, a standard for clear technical English used in aircraft manuals. They do not claim compliance with it.

- Write complete sentences with a capital letter and a full stop. A short note at the end of a line may be a fragment.
- Aim for 20 words or fewer per sentence. Put one idea in each sentence.
- Do not overuse sentences with a second clause after ", and", ", so", ", which", ", but" or ", not". One now and then is fine. Where several follow each other, give the second fact its own sentence or merge it into the first. If the clause adds nothing, delete it.
- Use the present tense and the active voice.
- Use one word for one thing. If the code says `parcel`, do not write "plot" or "lot" in the comment.
- Put the condition before the result: "If the file is empty, the function returns None."
- Name the thing. Avoid "this" or "it" when the reader could pick the wrong object.
- Say only what a thing can have or do. A normal is a vector and has no sides, so write "in front of the surface" and not "on the outward side of its normal".
- Define a term by what it is: first the kind of thing, then what sets it apart. Write "A facade is an outer wall, drawn in plan as a line" and not "A facade is a stretch of the outline between two corners". Do not begin with where the code stores it or how it is used, and do not explain it by what it is not.
- Read each definition as someone who does not know the project, and ask what it leaves open: which one, of what, apart from what? Answer the question in the text or remove the word that raises it. "One study of the workspace, as the file keeps it: a metric on test surfaces, apart from the criteria" leaves all three open. Write "Simulation that measures sun, sky or view at the test points".
- Use a word of architecture or building physics in its usual meaning. If a name in the code means something else, say so at its definition and report the name to the user.
- Give numbers with units. Write "waits 30 seconds" and not "waits a while".
- Spell out an abbreviation at first use in the file, unless every reader of the project knows it.
- Remove words that add no fact: "simply", "just", "obviously", "robust", "powerful", "seamless", "note that".
- Do not use emoji, jokes or decorative banners.
- Write in English unless the project uses another language.

Use these verbs with fixed meanings. The scheme comes from the rules for writing ISO standards, with "must" in place of "shall":

| Word | Meaning |
|---|---|
| must | Required. The code fails or gives wrong results otherwise. |
| should | Recommended. Exceptions are possible. |
| may | Allowed. |
| can | Possible. |

## 7. Python comments

- Put a block comment directly above the code it describes, at the same indentation.
- Start each line with `#` and one space.
- Wrap comment and docstring lines at 80 characters, unless the project sets another limit.
- Use end-of-line comments rarely. Leave at least two spaces before the `#`.
- Write a TODO only for real unfinished work. Include a link to an issue if one exists. Example: `# TODO(example.org/issues/42): Support multipolygons.`

## 8. Python docstrings

Write a docstring for every public module, class, function and method. For a private function, write one only if its behaviour is not obvious. A test function needs one only if its name does not explain the case.

- Start with a one-line summary. For a function, method or property, phrase it as a command: "Return the density", not "Returns the density".
- For a class, use a noun phrase that says what one object is: "Voxel masks for one criterion", not "Hold the voxel masks".
- If the function carries out a method, add one or two sentences after the summary that state, in academic terms, its purpose and its algorithmic approach. A small helper does not need them.
- Describe what the caller needs to know. Leave implementation details in comments.
- Do not repeat the function name as a sentence. `"""Process data."""` on `process_data` says nothing.
- State units, valid ranges, handling of missing values and side effects such as writing a file or modifying an argument.
- List an exception only if a caller could reasonably need to handle it.
- Say what the code does, including what it does not check.

If the project has no docstring format, use numpydoc for scientific code. Include only the sections that apply, in this order: Parameters, Returns, Yields, Raises, Warns, See Also, Notes, References, Examples.

For a class, describe the public fields under `Attributes`, after `Parameters` if there is one. For a dataclass or named tuple, use `Attributes` only, because its parameters are its fields. Do not repeat the description in a comment beside the field.

```python
@dataclass
class Parcel:
    """Piece of land with a single owner.

    Attributes
    ----------
    area_m2 : float
        Land area in square metres.
    owner : str or None
        Name of the owner. None if the land register has no entry.
    """
    area_m2: float
    owner: str | None
```

```python
def population_density(population, area_m2):
    """Return the number of residents per hectare.

    Parameters
    ----------
    population : int
        Number of residents. Negative values are not checked.
    area_m2 : float
        Land area in square metres.

    Returns
    -------
    float
        Residents per hectare.

    Raises
    ------
    ValueError
        If `area_m2` is zero or negative.

    Examples
    --------
    >>> population_density(500, 20_000)
    250.0
    """
    if area_m2 <= 0:
        raise ValueError("area_m2 must be greater than zero")
    # One hectare is 10,000 square metres.
    return population * 10_000 / area_m2
```

For a small function with an obvious interface, one line is enough.

## 9. Module docstrings

Use only the parts that apply, in this order:

1. **Summary**: one line that says what the module does. Do not use the file name or a title with an underline.
2. **Constraints and design reasons**: what must be true for the module to work and why it is built this way.
3. **Contents by group**: groups of functions, with at most three sentences per group. Leave details to each function's docstring.
4. **Conventions**: units, coordinate systems, array shapes and index order. Required when the module handles any of these.
5. **Background**: see section 10.
6. **References**: see section 10.

Do not list which other modules use the code. Such a list becomes false when another file changes. Name a caller only if it imposes a constraint.

## 10. Scientific background, citations and examples

### Where each kind of information belongs

Ask this question first: could a person use or change this code wrongly without the information? If yes, it belongs next to the code. If it only helps a person learn the subject, it belongs in a separate documentation page.

| Information | Place |
|---|---|
| Source or reason for one line, constant or formula | Comment above the line, with a short citation |
| Formula, assumptions, valid range and changes from the paper, for one function | `Notes` section of the function docstring |
| Method shared by several functions | Background section of the module docstring |
| Derivation, comparison of methods, validation, figures, history | Documentation page, such as `docs/methods/declination.md` |
| Short usage example | `Examples` section of the function docstring |
| Full workflow, or anything that needs data files or a graphics card | `examples/` folder |
| Proof that the result is correct | `tests/` folder |

Write each explanation in one place and point to it from the others. Two copies will drift apart.

### Background

- Explain the idea in plain words before the formula. Assume a reader with PhD-level knowledge of the subject and elementary programming skills.
- If a function calculates a physical or geometric quantity, present its physical or mathematical basis briefly in `Notes`. Formulas are welcome there.
- Define each scientific term at first use.
- Write the formula in plain text with the variable names from the code. Use LaTeX only if the project publishes rendered documentation.
- If the paper uses other symbols, say which symbol matches which variable.
- State what the method assumes and where it stops being valid.
- State every place where the code differs from the paper. Give the reason if it is known.
- Aim for at most 150 words. Move longer text to a documentation page and give its path.

### Citations

- In the text, use author and year: `Amanatides and Woo (1987)`. Add the equation, table or page when known: `(Duffie and Beckman 2006, pp. 13-14)`.
- Give the full entry once per module, under `References`: authors, year, title, publication, pages and DOI if there is one. A DOI is a permanent identifier for a publication.
- If only one function uses the source, put the entry in that function's docstring. If several do, put it in the module docstring.
- Cite the source that was actually used. If a formula was taken from a textbook that credits an older paper, cite the textbook and name the paper as its origin.
- Cite only what the code depends on: a method, a formula, a constant or a dataset. General reading belongs in the documentation page.

Citations need extra care from an LLM, because it can produce references that look real and are not:

- Never write a citation from memory. Take it from the user, the project or a source that you opened during the task.
- Check that the source contains the formula or value. A matching title is not enough.
- Do not add an equation or page number that you have not seen.
- If you cannot check a citation, leave it out and tell the user. Do not delete an existing citation because you could not check it.

### Examples

- Show one typical call. Add a second only for a case that surprises people, such as an edge value.
- Use small inputs, so that a reader can check the result by hand or against a known fact.
- Use doctest format in Python. Run the example and copy the real output. Never predict the output.
- Do not use random values, network access, files or a graphics card.
- An example teaches usage. It does not replace a test.

### A complete example

```python
import math


def solar_declination(day_of_year):
    """Return the approximate solar declination for a day of the year.

    Parameters
    ----------
    day_of_year : int
        Day number, where 1 is 1 January. The range is not checked.

    Returns
    -------
    float
        Declination in degrees, positive when the sun is north of the
        equator.

    Notes
    -----
    Solar declination is the angle between the sun at solar noon and the
    plane of the equator. It changes through the year because the Earth's
    axis is tilted. The formula, with the angle in degrees, is:

        declination = 23.45 * sin(360 * (284 + day_of_year) / 365)

    It assumes a circular orbit and a year of 365 days. Duffie and Beckman
    (2006, pp. 13-14) attribute it to Cooper (1969).

    References
    ----------
    Duffie, J. A. and Beckman, W. A. (2006). Solar Engineering of Thermal
    Processes, 3rd edition. Wiley, New York.

    Examples
    --------
    The value is highest near the June solstice, day 172:

    >>> round(solar_declination(172), 2)
    23.45
    """
    angle = math.radians(360 * (284 + day_of_year) / 365)
    # 23.45 degrees is the tilt of the Earth's axis used by the source.
    return 23.45 * math.sin(angle)
```

## 11. Check before you finish

1. Is every comment true for the code as it is now?
2. Does every stated reason have a source that you can point to?
3. Would a reader lose something if the comment were deleted? If not, delete the comments that you added.
4. Can a reader understand it without this conversation or the old code?
5. Do docstring parameters, defaults and exceptions match the function?
6. Does the diff leave unrelated comments and tool instructions untouched?
7. Did you check every citation that you added against its source?
8. Did you run every example that you added or changed?

### Second reading

If you wrote or rewrote the comments of a whole file, have them read once more by someone who has not seen the code or this conversation. An LLM can start a new agent for this. For a change of a few comments, read them again yourself.

The reader lists each place where a person would ask "what do you mean by that?":

- A thing is said to have or do something that it cannot.
- A project term is not explained in the file or in a named place.
- A rule or limit has no reason. "A part never spans two regions" needs "because the view is measured for each region separately". If the reason is not known, section 3 applies.
- A word such as "it", "this" or "them" can mean two things.
- A definition does not say what the thing is, or would surprise someone who knows the subject.

If a sentence is unclear, write it again from the start. Do not add a second sentence that corrects it.

Explain a term once, in the module docstring or at the parameter it belongs to. Check every corrected sentence against the code again.

In your reply, tell the user about contradictions you found, reasons you could not find, citations you could not check and comments you removed.

## 12. Automatic checks

Ruff is a Python checker. It can test docstring format, comment line length and commented-out code. It cannot test whether a comment is true, so read the text as well.

Run it on the files whose comments you wrote or cleaned:

```
.venv/Scripts/python.exe -m ruff check --extend-select D,W505,ERA001 --ignore D204 --config "lint.pydocstyle.convention='numpy'" --config "lint.pycodestyle.max-doc-length=80" path/to/file.py
```

`D` checks docstrings, `W505` checks the length of comment and docstring lines and `ERA001` finds commented-out code. `ERA001` sometimes flags a normal comment, so review its results before you delete anything. `D204` is left out because it asks for a blank line after a class docstring, which most classes in this project do not have. For a test file, add `D103` to `--ignore`.

Do not add these rules to `pyproject.toml` yet. Most older files do not pass them, and `tests/test_architecture.py` runs Ruff on the whole project. Do not clean an older file only to pass the check, unless the user asks.

If Python examples appear in docstrings, run them with `python -m doctest file.py`.

## Sources

- PEP 8, comments in Python: https://peps.python.org/pep-0008/
- PEP 257, docstrings in Python: https://peps.python.org/pep-0257/
- Google Python Style Guide: https://google.github.io/styleguide/pyguide.html
- numpydoc format: https://numpydoc.readthedocs.io/en/latest/format.html
- Formula in the section 10 example, as documented by pvlib: https://pvlib-python.readthedocs.io/en/stable/reference/generated/pvlib.solarposition.declination_cooper69.html
- ASD-STE100 Simplified Technical English: https://asd-ste100.org/
- ISO/IEC Directives, Part 2, verb meanings: https://iso.org/sites/directives/current/part2/index.xhtml

Sections 3 to 5 and 9 to 11 are mostly original to this document. They address common mistakes of LLMs, which these sources do not cover in detail.
