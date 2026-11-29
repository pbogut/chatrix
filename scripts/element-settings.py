"""Print the settings registry for the pinned Element Web checkout as Markdown."""
import io
import json
import re
import subprocess
import sys
import tarfile

REV = "a2a996ae50d802878bf48e4bbf3730004bdcc55c"
BASE = "apps/web/src/"
SOURCE = f"https://github.com/element-hq/element-web/blob/{REV}/{BASE}"


def registry(repo):
    archive = subprocess.check_output(["git", "-C", repo, "archive", REV,
        BASE + "settings", BASE + "i18n/strings/en_EN.json", BASE + "components/views/settings"])
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        files = {f.name[len(BASE):]: tar.extractfile(f).read().decode() for f in tar
                 if f.isfile() and f.name.endswith((".tsx", ".ts", ".json"))}
    source = files["settings/Settings.tsx"]
    strings = json.loads(files["i18n/strings/en_EN.json"])

    def english(key):
        value = strings
        for part in key.split("|"):
            if not isinstance(value, dict) or part not in value:
                return key
            value = value[part]
        return value if isinstance(value, str) else key

    def cell(value):
        return " ".join(str(value).split()).replace("|", r"\|")

    def scopes(value):
        return ", ".join(x.lower().replace("_", " ") for x in re.findall(r"SettingLevel\.(\w+)", value))

    scope_sets = {name: scopes(keys) for name, keys in re.findall(r"const (LEVELS_\w+) = \[(.*?)\];", source, re.S)}
    enum_values = {}
    for enum, data in re.findall(r"enum (Features|UIFeature) \{(.*?)\n\}", source + files["settings/UIFeature.ts"], re.S):
        for name, value in re.findall(r'(\w+) = "([^"]+)"', data):
            enum_values[f"{enum}.{name}"] = value
    rows = []
    for match in re.finditer(r'^    ("[^"\n]+"|\[[\w.]+\]): \{\n(.*?)^    \},', source, re.M | re.S):
        expr, body = match.groups()
        if "supportedLevels:" not in body:
            continue
        key = expr.strip('"[]')
        key = enum_values.get(key, key)
        level = re.search(r"^        supportedLevels: (.*?),\s*$", body, re.M)
        default = re.search(r"^        default: (\{\n.*?^        \}|[^\n]+?), *(?://[^\n]*)?$", body, re.M | re.S)
        label = re.search(r'^        displayName:.*?_td\("([^"]+)"', body, re.M | re.S)
        values = re.findall(r'value: ("[^"]+"|true|false|\d+), label: _td\("([^"]+)"\)', body)
        views = [path for path, text in files.items() if path.startswith("components/views/settings/")
                 and ".test." not in path and (f'"{key}"' in text or (expr.startswith("[") and expr[1:-1] in text))]
        condition = re.search(r'labsGroup: LabGroup\.(\w+)', body)
        group = ("Labs: " + condition[1]) if condition else None
        path = group or ", ".join(f"[{v.rsplit('/', 1)[1].split('.')[0]}]({SOURCE}{v})" for v in sorted(views))
        if not path:
            path = "Desktop" if key.startswith("Electron.") else "Deployment" if key.startswith("UIFeature.") else "Registry"
        line = source.count("\n", 0, match.start()) + 1
        default_value = cell(default[1]) if default else "unspecified"
        lev = (scope_sets.get(level[1]) or scopes(level[1])) if level else ""
        rows.append(f"| [`{key}`]({SOURCE}settings/Settings.tsx#L{line}) | {cell(english(label[1])) if label else ''} "
                    f"| `{default_value}` | {lev} | {', '.join(cell(english(label)) for _, label in values)} | {path} |")
    if len(rows) != source.split("export const SETTINGS: Settings = {", 1)[1].count("supportedLevels:"):
        raise ValueError("a settings entry did not match the registry format")
    print("# Element settings registry\n")
    print(f"Element Desktop 1.12.25, Element Web `{REV[:7]}`. {len(rows)} registry entries. "
          "Scopes are listed in upstream order. Source links identify the exact definitions and settings views. "
          "A registry entry can be internal or deployment-only; buttons and dialogs without registry keys need separate checks.\n")
    print("Regenerate with `python3 scripts/element-settings.py /path/to/element-web`.\n")
    print("| Key | English label | Default | Supported scopes | Named choices | Used by |")
    print("|---|---|---|---|---|---|")
    print("\n".join(rows))


if __name__ == "__main__":
    registry(sys.argv[1])
