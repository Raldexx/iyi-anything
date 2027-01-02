# Your first migration

Start with a function that takes values and returns a value. In an empty folder, make `m.py`:

```python
def twice(x: int):
    return x * 2
```

and `smoke_test.iyi` containing `exit 0` (`gate` needs one iyi test in the project).

```bash
iyi-anything record twice --module m.py --inputs '[{"args":[1]},{"args":[-4]},{"args":[0]}]'
iyi-anything bridge twice --module m.py
```

In Windows PowerShell, put the inputs in a file and pass `--inputs inputs.json`.

Keep the `seal` that `record` printed. In `iyi/twice/twice.iyi` replace the `raise "TODO: ..."` line:

```crystal
  n = args[0].as_i64?
  raise "unsupported input" if n.nil?
  Any.new(n * 2_i64)
```

```bash
iyi fmt iyi/twice/twice.iyi
iyi-anything gate twice --seal <seal>
iyi-anything bench twice
iyi-anything enable twice --seal <seal> --shadow
iyi-anything status twice        # after your application has run
iyi-anything disable twice       # restores the original file
```

A function this small is slower in iyi. It only shows the steps.
The full rules and the iyi traps are in [the skill file](../skills/iyi-anything/SKILL.md).
