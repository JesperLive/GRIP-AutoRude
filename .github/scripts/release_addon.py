"""
release_addon.py -- our own release program for addons.

Builds the package of an addon out of one commit, checks it against a release
that went out, and publishes it to GitHub, CurseForge, Wago and WoWInterface.
Python's standard library only, git, and gh for the download of the exam. The
same file lies in each addon that releases with it, so it imports nothing else.

Four rules hold everywhere:

- What is in the commit is what ships. The working tree is never read by pack,
  exam and publish.
- A form that this file does not know stops with its name. There is no guess.
- Every site gets the one zip that lies at the GitHub release.
- No file is sent twice on a guess. Before a file goes to a site, uploads.json
  at the GitHub release says so, and it says so again when the site took it.

Commands: pack, exam, publish, libs.

Created: 2026-12-30
Updated: 2026-12-31 (the tag is looked up in the form that GitHub takes; a dry run of a version to come)
"""

import argparse
import contextlib
import datetime
import fnmatch
import hashlib
import http.client
import io
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.parse
import zipfile
import zlib
from pathlib import Path
from typing import Any

TEXT = (".lua", ".md", ".toc", ".txt", ".xml")
VERSION_MARK = b"@project-version@"
OTHER_MARK = re.compile(rb"@(?!project-version@)(?:localization\(|[a-z]+(?:-[a-z]+)*@)")
SCALARS = ("package-as", "license-output", "enable-nolib-creation")
BLOCKS = {
    "manual-changelog": ("filename", "markup-type"),
    "move-folders": None,
    "externals": ("url", "tag", "commit", "branch", "path"),
    "ignore": None,
}
VERSIONS = "Libs/VERSIONS.txt"  # name, version and address of each library in the commit. It never ships.

# For each kind of game: the number of the kind at CurseForge, the list of patches at Wago, and the field at Wago.
# Wago lists the patches of Titan under wotlk as well, and its page names no field for titan.
KINDS = {
    "mainline": (517, "retail", "supported_retail_patches"),
    "classic": (67408, "classic", "supported_classic_patches"),
    "bcc": (73246, "bc", "supported_bc_patches"),
    "titan": (81212, "wotlk", "supported_wotlk_patches"),
    "mists": (79434, "mop", "supported_mop_patches"),
    "forever": (88568, "forever", "supported_forever_patches"),
}

BASES = {
    "github": "https://api.github.com",
    "github-files": "https://uploads.github.com",
    "curseforge": "https://wow.curseforge.com",
    "wago": "https://addons.wago.io",
    "wowinterface": "https://api.wowinterface.com",
}
# For each site after GitHub: the field of the .toc with its number, the same in the environment, its key, and
# where a person looks for the file.
SITES = {
    "curseforge": (
        "X-Curse-Project-ID",
        "CF_ADDON_ID",
        "CF_API_KEY",
        "https://authors.curseforge.com, Files of project",
    ),
    "wago": ("X-Wago-ID", "WAGO_ADDON_ID", "WAGO_API_TOKEN", "https://addons.wago.io, the versions of project"),
    "wowinterface": ("X-WoWI-ID", "WOWI_ADDON_ID", "WOWI_API_TOKEN", "https://www.wowinterface.com/downloads/info"),
}
ACCEPTED = {"curseforge": (200,), "wago": (201,), "wowinterface": (200, 202)}  # what a site answers to a file it took
KEY_NAMES = ("GH_TOKEN", "GITHUB_TOKEN", *(site[2] for site in SITES.values()))
LEDGER, NEW_LEDGER = "uploads.json", "uploads-new.json"
TIMEOUT = 300  # seconds without a byte from a site
PAUSE = 5  # seconds between two tries to read a list


class Stop(Exception):
    """Something is wrong or unknown, and the program ends before it does harm."""


class Refused(Exception):
    """A site did not take what was sent, or nothing was sent at all."""


class Unknown(Exception):
    """The file was sent, and no clear answer came back."""


def say(text=""):
    """Print one text in ASCII, without the value of any key."""
    for name in KEY_NAMES:
        value = os.environ.get(name, "").strip()
        if value:
            text = text.replace(value, "<%s>" % name)
    print(text.encode("ascii", "backslashreplace").decode(), flush=True)


# --- the commit ---------------------------------------------------------------------------------------------------


def git(repo, *args, data=None):
    done = subprocess.run(["git", "-C", str(repo), *args], input=data, capture_output=True)
    if done.returncode:
        raise Stop("git %s: %s" % (args[0], done.stderr.decode("utf-8", "replace").strip()))
    return done.stdout


def find_commit(repo, ref):
    """(commit, version) of a ref. The version is the tag itself, or what git describe says about another ref."""
    if ref.startswith("-"):
        raise Stop("%s is not a name of a commit" % ref)
    tag = (
        subprocess.run(["git", "-C", str(repo), "show-ref", "--verify", "--quiet", "refs/tags/" + ref]).returncode == 0
    )
    full = "refs/tags/" + ref if tag else ref
    commit = git(repo, "rev-parse", "--verify", full + "^{commit}").decode().strip()
    version = ref if tag else git(repo, "describe", "--tags", "--always", "--abbrev=12", commit).decode().strip()
    if not re.fullmatch(r"[A-Za-z0-9._+-]+", version):
        raise Stop("the version %s does not fit into the name of a file" % version)
    return commit, version


def newest_tag(repo):
    """The newest tag of a release in the history of HEAD."""
    try:
        return git(repo, "describe", "--tags", "--abbrev=0", "--match", "v*").decode().strip()
    except Stop:
        raise Stop("no tag that starts with v is in the history of HEAD, so name one with --tag") from None


def read_commit(repo, commit):
    """{path: content} of a commit, byte for byte as git holds it. A link or a submodule has the content None.

    The bytes come from cat-file, so neither a setting nor a .gitattributes changes a line end.
    """
    listed = []
    for entry in git(repo, "ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0"):
        if entry:
            head, _, path = entry.partition(b"\t")
            mode, _, name = head.split(b" ")
            listed.append((path.decode("utf-8"), name if mode.startswith(b"100") else None))
    wanted = [name for _, name in listed if name]
    stream, files = io.BytesIO(git(repo, "cat-file", "--batch", data=b"\n".join(wanted) + b"\n") if wanted else b""), {}
    for path, name in listed:
        files[path] = None
        if name:
            files[path] = stream.read(int(stream.readline().split()[2]))
            stream.read(1)
    return files


# --- .pkgmeta -----------------------------------------------------------------------------------------------------


def read_pkgmeta(text):
    """The parts of a .pkgmeta that our addons use, as a dict. Anything else stops with its name and line."""
    meta = {"manual-changelog": {}, "move-folders": {}, "externals": {}, "ignore": []}
    key, library, depth = "", "", 0
    for number, raw in enumerate(text.splitlines(), 1):
        line = re.sub(r"(^|\s)#.*$", "", raw).rstrip()
        if not line.strip():
            continue
        where = ".pkgmeta line %d: " % number
        indent, line = len(line) - len(line.lstrip()), line.strip()
        if line.startswith("- "):
            if key != "ignore":
                raise Stop(where + "a list under %s, which is not known here" % (key or "nothing"))
            meta["ignore"].append(line[2:].strip().strip("\"'").rstrip("/"))
            continue
        name, colon, value = (part.strip().strip("\"'") for part in line.partition(":"))
        if not colon:
            raise Stop(where + "%s is not known here" % line)
        if indent == 0:
            key, depth = name, 0
            if (key in SCALARS) != bool(value) or key not in (*SCALARS, *BLOCKS):
                raise Stop(where + "%s is not known here" % line)
            if value:
                meta[key] = value
            continue
        depth = depth or indent
        if key == "externals" and indent == depth and not value:
            library = name
            meta[key][library] = {}
        elif key == "externals" and indent > depth and value and name in BLOCKS[key]:
            meta[key][library][name] = value
        elif value and (key == "move-folders" or (key == "manual-changelog" and name in BLOCKS[key])):
            meta[key][name] = value
        else:
            raise Stop(where + "%s under %s is not known here" % (line, key))
    if "package-as" not in meta:
        raise Stop(".pkgmeta has no package-as")
    if meta.get("enable-nolib-creation", "no") != "no":
        raise Stop(".pkgmeta: enable-nolib-creation is %s, and only no is known here" % meta["enable-nolib-creation"])
    if meta["manual-changelog"].get("markup-type", "markdown") != "markdown":
        raise Stop(
            ".pkgmeta: markup-type is %s, and only markdown is known here" % meta["manual-changelog"]["markup-type"]
        )
    return meta


def is_left_out(path, ignore):
    """True for a path that does not ship: VERSIONS, a part with a dot in front, or what ignore names, with all below."""
    parts = path.split("/")
    above = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
    return (
        path == VERSIONS
        or any(part.startswith(".") for part in parts)
        or any(fnmatch.fnmatchcase(name, pattern) for name in above for pattern in ignore)
    )


# --- the package --------------------------------------------------------------------------------------------------


class Package:
    """What one commit gives: files, the .pkgmeta, the texts of the commit, and what is missing or marked.

    version is a name for a commit that has no tag yet.
    """

    def __init__(self, repo, ref, libs=None, version=""):
        self.commit, found = find_commit(repo, ref)
        self.version = version or found
        self.time = int(git(repo, "show", "-s", "--format=%ct", self.commit))
        self.source = read_commit(repo, self.commit)
        self.meta = read_pkgmeta(self.text(".pkgmeta"))
        self.name = self.meta["package-as"]
        self.missing, self.marks, self.files = [], [], {}
        ships = dict(self.source)
        for library in self.meta["externals"]:
            if any(path.startswith(library + "/") for path in self.source):
                continue
            folder = Path(libs or "", library.removeprefix("Libs/"))
            if libs is None or not folder.is_dir():
                self.missing.append(library)
                continue
            for path in folder.rglob("*"):
                if path.is_file():
                    ships[library + "/" + path.relative_to(folder).as_posix()] = path.read_bytes()
        moved = set()
        for path in sorted(ships):
            data = ships[path]
            if is_left_out(path, self.meta["ignore"]):
                continue
            if data is None:
                raise Stop("%s is a link or a submodule, and neither can ship" % path)
            data = self.finish_text(path, data)
            target = self.name + "/" + path
            for old, new in self.meta["move-folders"].items():
                if target.startswith(old + "/"):
                    target = new + target[len(old) :]
                    moved.add(old)
            self.files[target] = data
        for old, new in self.meta["move-folders"].items():
            if old not in moved:
                raise Stop(".pkgmeta: move-folders names %s, and no such folder ships" % old)
            if self.license():
                self.files[new + "/" + self.license()] = self.finish_text(self.license(), ships[self.license()])

    def text(self, path):
        data = self.source.get(path)
        if data is None:
            raise Stop("%s is not in the commit" % path)
        return data.decode("utf-8-sig").replace("\r\n", "\n")

    def changelog(self):
        return self.text(self.meta["manual-changelog"].get("filename", "CHANGELOG.md"))

    def license(self):
        """The name of the licence file, or an empty text for an addon that names none and has none."""
        name = self.meta.get("license-output", "LICENSE")
        if self.source.get(name) is None:
            if "license-output" in self.meta:
                raise Stop(".pkgmeta: license-output names %s, and the commit does not have it" % name)
            return ""
        return name

    def finish_text(self, path, data):
        """The content as it ships: the version and CRLF in a text, everything else as it is."""
        if not path.lower().endswith(TEXT):
            return data
        for mark in OTHER_MARK.finditer(data):
            name = mark.group().decode()
            self.marks.append("%s:%d: %s" % (path, data.count(b"\n", 0, mark.start()) + 1, name))
        return data.replace(VERSION_MARK, self.version.encode()).replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")

    def must_be_whole(self):
        if self.marks:
            raise Stop("a mark that this program does not fill in:\n  " + "\n  ".join(self.marks))
        if self.missing:
            raise Stop("a library is neither in the commit nor in --libs: " + ", ".join(self.missing))

    def toc(self):
        """The fields of the main .toc, as they ship."""
        path = "%s/%s.toc" % (self.name, self.name)
        if path not in self.files:
            raise Stop("the package has no %s" % path)
        return dict(re.findall(r"^## *([^:\r\n]+?) *: *(.*?) *\r?$", self.files[path].decode("utf-8-sig"), re.M))

    def interfaces(self):
        """[(number, kind of game, patch)] in the order of the main .toc."""
        numbers = self.toc().get("Interface", "").replace(",", " ").split()
        if not numbers:
            raise Stop("the main .toc has no ## Interface:")
        return [(int(number), *read_interface(number)) for number in numbers]

    def zip_name(self):
        return "%s-%s.zip" % (self.name, self.version)

    def zip_bytes(self):
        """The zip. Its bytes can differ from one build of zlib to the next, and the files in it cannot.

        Its first entry is the folder of the addon, as in a zip of zip -r. Wago takes a zip for something else when its
        first entry is a packed .md file, and refused EMS v2.8.1 for that (found with 19 forms on 2027-01-01).
        """
        stamp = time.gmtime(self.time)[:6]
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for path in (self.name + "/", *sorted(self.files)):
                entry = zipfile.ZipInfo(path, stamp)
                entry.create_system = 3
                entry.external_attr = (0o40755 << 16) | 0x10 if entry.is_dir() else 0o100644 << 16
                how = zipfile.ZIP_STORED if entry.is_dir() else zipfile.ZIP_DEFLATED
                z.writestr(entry, self.files.get(path, b""), how, 9)
        return out.getvalue()

    def fingerprint(self):
        """One sha256 for all files: over the sorted names, each behind the sha256 of its content."""
        lines = ["%s  %s\n" % (hashlib.sha256(self.files[path]).hexdigest(), path) for path in sorted(self.files)]
        return hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()

    def library_addresses(self):
        """Where the libraries come from: a line for each from VERSIONS, and the externals of .pkgmeta."""
        listed = self.text(VERSIONS).splitlines() if self.source.get(VERSIONS) is not None else []
        return listed + [library.get("url", "") for library in self.meta["externals"].values()]

    def release_json(self):
        title = re.sub(r"\|c[0-9A-Fa-f]{8}|\|r", "", self.toc().get("Title", self.name)).strip()
        release = {
            "name": title,
            "version": self.version,
            "filename": self.zip_name(),
            "nolib": False,
            "files": self.fingerprint(),
            "metadata": [{"flavor": kind, "interface": number} for number, kind, _ in self.interfaces()],
        }
        return json.dumps({"releases": [release]}, separators=(",", ":")).encode("ascii")


def read_interface(number):
    """(kind of game, patch) of an Interface number: 120107 is ("mainline", "12.1.7")."""
    if not re.fullmatch(r"[0-9]{5,6}", number):
        raise Stop("the Interface number %s is not known here" % number)
    major, minor, patch = int(number) // 10000, int(number) // 100 % 100, int(number) % 100
    if major == 1:
        kind = "forever" if minor >= 60 else "classic"
    elif major == 3 and minor >= 80:
        kind = "titan"
    else:
        kind = {2: "bcc", 5: "mists"}.get(major) or ("mainline" if major >= 6 else None)
    if kind is None:
        raise Stop("the Interface number %s belongs to a game that is not known here" % number)
    return kind, "%d.%d.%d" % (major, minor, patch)


def pack(args):
    package = Package(args.repo, args.ref, args.libs)
    package.must_be_whole()
    out = Path(args.out)
    if args.no_zip:
        for folder in sorted({path.split("/")[0] for path in package.files}):
            if (out / folder).exists():
                raise Stop("%s is there already, and old files would stay in it" % (out / folder))
        for path, data in package.files.items():
            (out / path).parent.mkdir(parents=True, exist_ok=True)
            (out / path).write_bytes(data)
        say("%s: %d files as folders in %s" % (package.version, len(package.files), out))
        return 0
    content, notes = package.zip_bytes(), package.release_json()
    out.mkdir(parents=True, exist_ok=True)
    (out / package.zip_name()).write_bytes(content)
    (out / "release.json").write_bytes(notes)
    say("%s: %d files, %d bytes in %s" % (package.version, len(package.files), len(content), out / package.zip_name()))
    return 0


# --- the exam -----------------------------------------------------------------------------------------------------


def slug_of(repo):
    """OWNER/NAME of the repository at GitHub."""
    found = re.search(
        r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?\s*$", git(repo, "ls-remote", "--get-url", "origin").decode()
    )
    if not found:
        raise Stop("origin is not a repository at GitHub")
    return found.group(1)


def read_zip(source):
    with zipfile.ZipFile(source) as z:
        return {entry.filename: z.read(entry) for entry in z.infolist() if not entry.is_dir()}


def download_zip(slug, tag):
    """The files of the one zip at a GitHub release."""
    with tempfile.TemporaryDirectory() as folder:
        done = subprocess.run(
            ["gh", "release", "download", tag, "--repo", slug, "--pattern", "*.zip", "--dir", folder],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if done.returncode:
            raise Stop("gh release download: %s" % done.stderr.strip())
        zips = sorted(Path(folder).glob("*.zip"))
        if len(zips) != 1:
            raise Stop("the release %s has %d zips, and the exam needs one" % (tag, len(zips)))
        return read_zip(zips[0])


def exam(args):
    tag = args.tag or newest_tag(args.repo)
    package = Package(args.repo, tag)
    theirs = read_zip(args.zip) if args.zip else download_zip(slug_of(args.repo), tag)
    for mark in package.marks:
        say("  mark left as it is: %s" % mark)
    if package.missing:
        prefixes = tuple("%s/%s/" % (package.name, library) for library in package.missing)
        libraries = [path for path in theirs if path.startswith(prefixes)]
        for path in libraries:
            del theirs[path]
        say(
            "  %d files of %d libraries are taken out of the zip, because the commit does not have them: %s"
            % (len(libraries), len(package.missing), ", ".join(package.missing))
        )
    ours = package.files
    lines = ["only in the release: " + path for path in sorted(set(theirs) - set(ours))]
    lines += ["only in ours: " + path for path in sorted(set(ours) - set(theirs))]
    for path in sorted(set(ours) & set(theirs)):
        a, b = ours[path], theirs[path]
        if a != b:
            at = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
            around = slice(max(0, at - 20), at + 40)
            lines.append("other content: %s, first at byte %d: ours %r, release %r" % (path, at, a[around], b[around]))
    for line in lines:
        say("  " + line)
    say(
        "%s %s: %d files of ours, %d of the release, %d differences"
        % (package.name, tag, len(ours), len(theirs), len(lines))
    )
    return 1 if lines else 0


# --- the sites ----------------------------------------------------------------------------------------------------


def request(method, url, headers, body=None):
    """(status, headers, body) of one call. Refused when nothing was sent, Unknown when no answer came after that."""
    parts = urllib.parse.urlsplit(url)
    kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = kind(parts.netloc, timeout=TIMEOUT)
    try:
        try:
            connection.connect()
        except OSError as e:
            raise Refused(
                "%s cannot be reached (%s), and nothing was sent" % (parts.hostname, type(e).__name__)
            ) from None
        try:
            path = parts.path + ("?" + parts.query if parts.query else "")
            # A site that refuses a big file can close before it has read it all, and its answer still waits.
            with contextlib.suppress(ConnectionError):
                connection.request(method, path, body, {"User-Agent": "release_addon.py", **headers})
            answer = connection.getresponse()
            return answer.status, answer.headers, answer.read()
        except (OSError, http.client.HTTPException) as e:
            raise Unknown("no answer (%s)" % type(e).__name__) from None
    finally:
        connection.close()


def ask(url, headers):
    """(status, body) of a call that only reads. It is safe to repeat, so there are three tries."""
    problem = ""
    for attempt in range(3):
        if attempt:
            time.sleep(PAUSE)
        try:
            status, answered, body = request("GET", url, headers)
            if status in (301, 302, 303, 307, 308):  # a file at GitHub lies elsewhere, and the key does not go there
                status, _, body = request("GET", answered["Location"], {})
        except (Refused, Unknown) as e:
            problem = str(e)
            continue
        if status < 500:
            return status, body
        problem = "status %d" % status
    raise Refused("%s: %s, three times" % (urllib.parse.urlsplit(url).hostname, problem))


def send(url, headers, body, method="POST", good=range(200, 300)):
    """The body of the answer to a call that changes something. Only a status from 400 to 499 is a clear refusal."""
    status, _, answer = request(method, url, headers, body)
    if status in good:
        return answer
    text = "status %d: %s" % (status, answer.decode("utf-8", "replace").strip()[:1000])
    raise (Refused if 400 <= status < 500 else Unknown)(text)


def ask_json(url, headers):
    status, body = ask(url, headers)
    if status != 200:
        raise Refused("status %d: %s" % (status, body.decode("utf-8", "replace").strip()[:1000]))
    try:
        return json.loads(body)
    except ValueError:
        raise Refused("the answer is not JSON") from None


def form(fields, file_field, file_name, content):
    """(content type, body) of a form with texts and one file."""
    line = "release-addon-" + secrets.token_hex(16)
    parts = [
        '--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (line, name, value)
        for name, value in fields.items()
    ]
    head = '--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: application/zip\r\n\r\n'
    body = "".join(parts).encode("utf-8") + (head % (line, file_field, file_name)).encode("utf-8") + content
    return "multipart/form-data; boundary=" + line, body + ("\r\n--%s--\r\n" % line).encode("ascii")


def key_of(name):
    """The value of a key, or an empty text. A value that no header can carry stops without being shown."""
    value = os.environ.get(name, "").strip()
    if not re.fullmatch(r"[!-~]*", value):
        raise Stop("the value of %s has a space or a letter in it that no key has" % name)
    return value


def site_headers(site, key):
    if site == "curseforge":
        return {"X-Api-Token": key}
    if site == "wowinterface":
        return {"x-api-token": key}
    return {"Authorization": "Bearer " + key, "Accept": "application/json"} if key else {"Accept": "application/json"}


def find_patches(site, key, interfaces):
    """What a site calls the patches of the .toc. A patch it does not know stops everything."""
    path = {
        "curseforge": "/api/game/versions",
        "wago": "/api/data/game",
        "wowinterface": "/addons/compatible.json",
    }[site]
    # The list of WoWInterface is open, so its key stays at home.
    listed = ask_json(BASES[site] + path, {} if site == "wowinterface" else site_headers(site, key))
    found = []
    try:
        for number, kind, patch in interfaces:
            if site == "curseforge":
                hits = [v["id"] for v in listed if v["name"] == patch and v["gameVersionTypeID"] == KINDS[kind][0]]
            elif site == "wago":
                hits = [patch] if patch in listed["patches"][KINDS[kind][1]] else []
            else:
                hits = [v["id"] for v in listed if str(v["interface"]) == str(number)]
            if not hits:
                raise Stop("%s does not know the patch %s (%s, %d). Nothing was sent." % (site, patch, kind, number))
            found.append(hits[0])
    except (KeyError, TypeError):
        raise Refused("its list of patches has another form than before") from None
    return found


def bbcode(text):
    """One paragraph of Markdown in BBCode: code, a sign behind a backslash, links, bold and italic."""
    kept = []

    def keep(part):
        kept.append(part)
        return "\0%d\0" % (len(kept) - 1)

    text = re.sub(r"`([^`]+)`", lambda m: keep('[font="monospace"]%s[/font]' % m.group(1)), text)
    text = re.sub(r"\\([!-/:-@\[-`{-~])", lambda m: keep(m.group(1)), text)
    text = re.sub(r"\[([^\]]+)\]\((\S+?)\)", r'[url="\2"]\1[/url]', text)
    text = re.sub(r"\*\*(.+?)\*\*", r"[b]\1[/b]", text)
    text = re.sub(r"(?<![\w*])\*(?! )([^*]+)\*(?![\w*])", r"[i]\1[/i]", text)
    return re.sub("\0(\\d+)\0", lambda m: kept[int(m.group(1))], text)


def to_bbcode(text):
    """A changelog in BBCode. It knows headings, lists, quotes, rules and paragraphs, and joins a line that goes on.

    WoWInterface reads a letter outside ASCII as two or three others, so each of them goes as a number, &#8594;.
    """
    out, words, mark, depths, blank = [], [], "", [], False

    def end_paragraph():
        nonlocal mark
        if words:
            out.append(mark + bbcode(" ".join(words)))
            out.extend([] if depths else [""])
        words.clear()
        mark = ""

    def end_lists(depth=-1):
        end_paragraph()
        while depths and depths[-1] > depth:
            depths.pop()
            out.extend(["[/list]"] if depths else ["[/list]", ""])

    for line in text.split("\n"):
        depth, line = len(line) - len(line.lstrip()), line.strip()
        heading, item = re.match(r"(#+)\s+(.*)", line), re.match(r"[-*+]\s+(.*)", line)
        if not line:
            end_paragraph()
        elif heading:
            end_lists()
            out.extend(['[size="%d"]%s[/size]' % (max(7 - len(heading.group(1)), 3), bbcode(heading.group(2))), ""])
        elif re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", line):
            end_lists()
            out.extend(["_" * 77, ""])
        elif line.startswith(">"):
            end_lists()
            quoted = bbcode(line[1:].strip())
            if out[-2:] == ["[/quote]", ""] and not blank:
                out[-2:] = [quoted, "[/quote]", ""]
            else:
                out.extend(["[quote]", quoted, "[/quote]", ""])
        elif item:
            end_lists(depth)
            if not depths or depths[-1] < depth:
                depths.append(depth)
                out.append("[list]")
            mark = "[*]"
            words.append(item.group(1))
        else:
            if blank and depths and depth <= depths[-1]:
                end_lists(depth - 1)
            words.append(line)
        blank = not line
    end_lists()
    return "\n".join(out).strip().encode("ascii", "xmlcharrefreplace").decode("ascii")


def site_call(site, number, package, patches):
    """(url, fields, name of the file field) of the upload to one site.

    Each site gets the whole changelog, as the packager sent it. LazyGrip's site reads the sections at Wago, with their
    headings. WoWInterface shows Markdown as it is written, so it gets BBCode.
    """
    level = next((word for word in ("alpha", "beta") if word in package.version.lower()), "")
    if site == "wowinterface":
        fields = {
            "id": number,
            "version": package.version.removeprefix("v"),
            "compatible": ",".join(patches),
            "changelog": to_bbcode(package.changelog()),
        }
        return BASES[site] + "/addons/update", fields, "updatefile"
    if site == "wago":
        metadata = {"label": package.version, "stability": level or "stable", "changelog": package.changelog()}
        for (_, kind, _), patch in zip(package.interfaces(), patches, strict=True):
            metadata.setdefault(KINDS[kind][2], []).append(patch)
        url = "%s/api/projects/%s/version" % (BASES[site], number)
    else:
        metadata = {
            "changelog": package.changelog(),
            "changelogType": "markdown",
            "displayName": package.version,
            "gameVersions": patches,
            "releaseType": level or "release",
        }
        found = [re.search(r"repos\.curseforge\.com/wow/([^/\s]+)", address) for address in package.library_addresses()]
        names = sorted({m.group(1) for m in found if m})
        if names:
            metadata["relations"] = {"projects": [{"slug": name, "type": "embeddedLibrary"} for name in names]}
        url = "%s/api/projects/%s/upload-file" % (BASES[site], number)
    return url, {"metadata": json.dumps(metadata)}, "file"


def read_notes(package):
    """The newest section of the changelog, without its heading. The heading has to be the one of this version."""
    path = package.meta["manual-changelog"].get("filename", "CHANGELOG.md")
    heading, body = "", []
    for line in package.changelog().split("\n"):
        if not heading and re.match(r"##\s", line):
            heading = line
        elif heading and re.match(r"##\s+\\?\[", line):
            break
        elif heading:
            body.append(line)
    if re.search(r"TBD|UNRELEASED", heading, re.I):
        raise Stop("the newest heading of %s has a placeholder: %s" % (path, heading))
    found = re.fullmatch(r"## \\?\[v?([^\]\\]+)\\?\] - (\d{4}-\d{2}-\d{2})\s*", heading)
    try:
        datetime.date.fromisoformat(found.group(2) if found else "")
    except ValueError:
        raise Stop("the newest heading of %s has no real date: %s" % (path, heading or "there is none")) from None
    if found and found.group(1) != package.version.removeprefix("v"):
        raise Stop("the newest section of %s is for %s, and the tag is %s" % (path, found.group(1), package.version))
    if not "\n".join(body).strip():
        raise Stop("the newest section of %s is empty" % path)
    return "\n".join(body).strip()


# --- GitHub -------------------------------------------------------------------------------------------------------


class GitHub:
    """The release of one tag at GitHub, with the record of what the other sites took."""

    def __init__(self, slug, package):
        self.slug, self.tag, self.commit = slug, package.version, package.commit
        self.key = key_of("GH_TOKEN") or key_of("GITHUB_TOKEN")
        self.release: Any = None
        self.assets, self.sites = {}, {}

    def headers(self, **more):
        base = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self.key:
            base["Authorization"] = "Bearer " + self.key
        return {**base, **more}

    def url(self, path):
        return "%s/repos/%s/%s" % (BASES["github"], self.slug, path)

    def read(self, is_tag=True):
        """Read the release and its record. This changes nothing."""
        # GitHub's page names tags/TAG for this address, and GitHub answers that with 422 (six addons, 2026-12-31).
        status, body = ask(self.url("commits/refs/tags/" + self.tag), self.headers())
        if status not in (200, 404, 422):
            raise Refused("status %d for the tag" % status)
        if status != 200 and is_tag:
            raise Stop("GitHub does not have the tag %s yet. Push it, and run again" % self.tag)
        found = json.loads(body)["sha"] if status == 200 else self.commit
        if found != self.commit:
            raise Stop("the tag %s is commit %s here and %s at GitHub" % (self.tag, self.commit, found))
        status, body = ask(self.url("releases/tags/" + self.tag), self.headers())
        if status == 404:
            return
        if status != 200:
            raise Refused("status %d for the release" % status)
        self.release = json.loads(body)
        self.assets = {asset["name"]: asset for asset in self.release["assets"]}
        # A run that ended between the two steps of write() leaves the newer record under the second name.
        for name in (NEW_LEDGER, LEDGER):
            if self.whole(name):
                try:
                    self.sites = json.loads(self.content(name))["sites"]
                except (ValueError, KeyError, TypeError):
                    raise Stop("%s at the release %s cannot be read" % (name, self.tag)) from None
                return

    def whole(self, name):
        """True for a file that GitHub holds completely. One whose upload broke off has another state."""
        return name in self.assets and self.assets[name].get("state") == "uploaded"

    def content(self, name):
        status, body = ask(
            self.url("releases/assets/%d" % self.assets[name]["id"]), self.headers(Accept="application/octet-stream")
        )
        if status != 200:
            raise Refused("status %d for %s" % (status, name))
        return body

    def remove(self, name):
        send(self.url("releases/assets/%d" % self.assets[name]["id"]), self.headers(), None, "DELETE")
        del self.assets[name]

    def add(self, name, content):
        if name in self.assets:
            self.remove(name)
        kind = "application/zip" if name.endswith(".zip") else "application/json"
        url = "%s/repos/%s/releases/%d/assets?name=%s" % (
            BASES["github-files"],
            self.slug,
            self.release["id"],
            urllib.parse.quote(name),
        )
        self.assets[name] = json.loads(send(url, self.headers(**{"Content-Type": kind}), content))

    def rename_new_ledger(self):
        if LEDGER in self.assets:
            self.remove(LEDGER)
        asset = self.assets[NEW_LEDGER]
        send(
            self.url("releases/assets/%d" % asset["id"]), self.headers(), json.dumps({"name": LEDGER}).encode(), "PATCH"
        )
        self.assets[LEDGER] = self.assets.pop(NEW_LEDGER)

    def write(self, site, entry):
        """Set or take out the entry of one site. At each moment one whole record lies at the release."""
        if self.whole(NEW_LEDGER):
            self.rename_new_ledger()
        sites = {name: old for name, old in self.sites.items() if name != site}
        if entry:
            sites[site] = entry
        self.add(NEW_LEDGER, json.dumps({"version": self.tag, "sites": sites}, indent=1).encode("ascii"))
        self.sites = sites
        self.rename_new_ledger()

    def publish(self, zip_name, content, about, notes):
        """Make what is missing of the release: the page, the first record, the zip and release.json.

        The record comes before the zip, so a zip without a record was made by another program.
        """
        if self.release is None:
            page = self.page(notes)
            self.release = json.loads(send(self.url("releases"), self.headers(), json.dumps(page).encode("ascii")))
            self.assets = {}
        if "github" not in self.sites:
            self.write("github", {"number": self.release["id"], "time": now(), "state": "sending"})
        if not self.whole(zip_name):
            self.add(zip_name, content)
        if not self.whole("release.json"):
            self.add("release.json", about)
        if not self.is_done():
            self.write("github", {"number": self.release["id"], "time": now(), "state": "done"})

    def is_done(self):
        return self.sites.get("github", {}).get("state") == "done"

    def page(self, notes):
        early = any(word in self.tag.lower() for word in ("alpha", "beta"))
        return {"tag_name": self.tag, "name": self.tag, "body": notes, "draft": False, "prerelease": early}

    def check_zip(self, zip_name, files):
        """The zip that lies at the release, or None. It has to hold the names and the contents of files.

        What the sites have of a release that another program made is not known, so such a release stops.
        """
        there = None
        for name in sorted(self.assets):
            if not name.endswith(".zip"):
                continue
            if not self.sites:
                raise Stop(
                    "the release %s at GitHub has %s and no %s, so another program made it, and what the sites have "
                    "of it is not known. Nothing was sent." % (self.tag, name, LEDGER)
                )
            if not self.whole(name):
                continue
            content = self.content(name)
            try:
                same = name == zip_name and read_zip(io.BytesIO(content)) == files
            except (zipfile.BadZipFile, zlib.error):
                same = False
            if not same:
                raise Stop("the release %s at GitHub has another zip, %s. Nothing was sent." % (self.tag, name))
            there = content
        return there


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# --- publish ------------------------------------------------------------------------------------------------------


def print_call(method, url, headers, fields, file=""):
    say("  %s %s" % (method, url))
    for name, value in {**headers, **fields}.items():
        say("    %s: %s" % (name, value))
    if file:
        say("    " + file)


def send_to_site(hub, site, number, key, call, package, content):
    """The line for one site after its upload. The record at GitHub is written before and after it."""
    url, fields, file_field = call
    try:
        hub.write(site, {"number": number, "time": now(), "state": "sending"})
    except (Refused, Unknown) as e:
        return False, "not sent, because uploads.json could not be written: %s" % e
    kind, body = form(fields, file_field, package.zip_name(), content)
    try:
        answer = send(url, {**site_headers(site, key), "Content-Type": kind}, body, good=ACCEPTED[site])
        file = read_file_number(site, answer)
    except Refused as e:
        try:
            hub.write(site, None)
        except (Refused, Unknown) as second:
            return False, "refused, %s. uploads.json still says sending (%s), so the next run needs --only %s" % (
                e,
                second,
                site,
            )
        return False, "refused, %s" % e
    except Unknown as e:
        return False, "%s. %s" % (e, unknown_text(site, number))
    done = {"number": number, "time": now(), "state": "done", **file}
    line = "done, number %s" % number + ("".join(", file %s" % n for n in file.values()))
    try:
        hub.write(site, done)
    except (Refused, Unknown) as e:
        return False, "%s, but uploads.json could not be written (%s) and still says sending. Do not send it again" % (
            line,
            e,
        )
    return True, line


def read_file_number(site, answer):
    """{"file": number} from CurseForge, whose yes is a number. The other sites promise none."""
    if site != "curseforge":
        return {}
    try:
        return {"file": int(json.loads(answer)["id"])}
    except (ValueError, KeyError, TypeError):
        raise Unknown("the answer has no number of a file") from None


def unknown_text(site, number):
    where = "%s%s%s" % (SITES[site][3], "" if site == "wowinterface" else " ", number)
    return "Unknown whether the file arrived. Look at %s. Only when it is not there, run again with --only %s" % (
        where,
        site,
    )


def publish(args):
    tag = args.tag or (newest_tag(args.repo) if args.dry_run else "")
    is_tag = git(args.repo, "tag", "--list", tag).decode().split() == [tag]
    if not is_tag and not args.dry_run:
        raise Stop("%s is not a tag" % (tag or "an empty text"))
    if not is_tag and not re.fullmatch(r"v\d[A-Za-z0-9._+-]*", tag):
        raise Stop("%s is neither a tag nor a version such as v1.2.3" % tag)
    package = Package(args.repo, tag if is_tag else "HEAD", version=tag)
    if not is_tag:
        say("%s is not a tag yet. This is what commit %s would send as %s." % (tag, package.commit[:12], tag))
    # For a dry run: the package and the notes are whole, and each site with a number and a key gave its patches.
    good = True
    try:
        package.must_be_whole()
    except Stop as e:
        if not args.dry_run:
            raise
        good = False
        say("A real run would stop here: %s" % e)
    try:
        notes = read_notes(package)
    except Stop as e:
        if not args.dry_run:
            raise
        good, notes = False, ""
        say("A real run would stop here: %s" % e)
    interfaces, toc = package.interfaces(), package.toc()
    about = package.release_json()
    wanted = args.only.split(",") if args.only else ["github", *SITES]
    for site in wanted:
        if site not in ("github", *SITES):
            raise Stop("--only: %s is not a site. The sites are github, %s" % (site, ", ".join(SITES)))
    numbers = {site: toc.get(field) or os.environ.get(name, "").strip() for site, (field, name, _, _) in SITES.items()}
    keys = {site: key_of(names[2]) for site, names in SITES.items()}
    hub = GitHub(slug_of(args.repo), package)
    lacking = [SITES[site][2] for site in SITES if site in wanted and numbers[site] and not keys[site]]
    lacking += [] if hub.key else ["GH_TOKEN or GITHUB_TOKEN"]
    if lacking:
        problem = "a site is to get the release and there is no key: %s. Nothing was sent." % ", ".join(lacking)
        if not args.dry_run:
            raise Stop(problem)
        say("A real run would stop here: %s" % problem)
    results, calls, content = {}, {}, None

    if hub.key:
        try:
            hub.read(is_tag)
            content = hub.check_zip(package.zip_name(), package.files)
        except (Stop, Refused) as e:
            if not args.dry_run:
                raise
            say("A real run would stop here: %s" % e)
    content = content or package.zip_bytes()
    for site in SITES:
        entry = hub.sites.get(site, {})
        if not numbers[site]:
            results[site] = True, "left out, because neither the .toc nor %s has its number" % SITES[site][1]
        elif entry.get("state") == "done":
            results[site] = True, "done before, number %s, %s" % (entry["number"], entry["time"])
        elif site not in wanted:
            results[site] = False, "not done, and --only does not name it"
        elif entry and not args.only:
            results[site] = False, unknown_text(site, numbers[site])
        elif args.dry_run and site == "curseforge" and not keys[site]:
            results[site] = False, "CurseForge gives its list of patches only with a key, and CF_API_KEY is not set"
        else:
            try:
                patches = find_patches(site, keys[site], interfaces)
                calls[site] = site_call(site, numbers[site], package, patches)
            except Refused as e:
                good = good and not keys[site]
                results[site] = False, "not sent, because its list of patches did not come: %s" % e

    file = "%s, %d files, %d bytes" % (package.zip_name(), len(package.files), len(content))
    if args.dry_run:
        results["github"] = True, "done before" if hub.is_done() else "dry run, nothing was sent"
        if not hub.key:
            results["github"] = False, "not read, because neither GH_TOKEN nor GITHUB_TOKEN is set"
        if not hub.is_done() and "github" in wanted:
            say("github:")
            print_call("POST", hub.url("releases"), {"Authorization": "Bearer <GH_TOKEN>"}, hub.page(json.dumps(notes)))
            record = LEDGER + ": site, number and time, before and after each file"
            for name in (record, file, "release.json: " + about.decode()):
                say("    then the file " + name)
        for site, (url, fields, file_field) in calls.items():
            say("%s:" % site)
            shown = {name: json.dumps(value) if name == "changelog" else value for name, value in fields.items()}
            print_call("POST", url, site_headers(site, "<%s>" % SITES[site][2]), shown, "%s: %s" % (file_field, file))
            results[site] = True, "dry run, nothing was sent"
    else:
        try:
            if "github" in wanted:
                hub.publish(package.zip_name(), content, about, notes)
            entry = hub.sites.get("github", {})
            results["github"] = (
                hub.is_done(),
                "done, number %s, %s" % (entry["number"], entry["time"]) if hub.is_done() else "not done",
            )
        except (Refused, Unknown) as e:
            results["github"] = False, "%s. Run again: the program reads first what GitHub has" % e
        for site, call in calls.items():
            if not hub.whole(package.zip_name()):
                results[site] = False, "not sent, because the release at GitHub does not have the zip"
            else:
                results[site] = send_to_site(hub, site, numbers[site], keys[site], call, package, content)
        good = all(done for done, _ in results.values())
    for site in ("github", *SITES):
        say("%s: %s" % (site, results[site][1]))
    return 0 if good else 1


# --- libs ---------------------------------------------------------------------------------------------------------


def libs(args):
    repo = Path(args.repo)
    meta = read_pkgmeta((repo / ".pkgmeta").read_text(encoding="utf-8-sig"))
    files, lines, writes = read_zip(args.zip), [], {}
    for library, source in meta["externals"].items():
        prefix = "%s/%s/" % (meta["package-as"], library)
        found = {path[len(meta["package-as"]) + 1 :]: data for path, data in files.items() if path.startswith(prefix)}
        if not found:
            raise Stop("the zip has no %s" % prefix)
        for path in found:
            if any(part in ("", ".", "..") or "\\" in part or ":" in part for part in path.split("/")):
                raise Stop("the zip has the name %s, which leads elsewhere" % path)
        extra = {p.relative_to(repo).as_posix() for p in (repo / library).rglob("*") if p.is_file()} - set(found)
        if extra:
            raise Stop(
                "%s has files that the zip does not have, for example %s. Nothing was written." % (library, min(extra))
            )
        writes.update(found)
        lines.append(
            "%s  %s  %s\n"
            % (
                library.removeprefix("Libs/"),
                source.get("tag") or source.get("commit") or source.get("branch", "?"),
                source.get("url", "?"),
            )
        )
    if not lines:
        raise Stop(".pkgmeta names no library")
    for path, data in writes.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_bytes(data)
    with open(repo / "Libs" / "VERSIONS.txt", "w", encoding="utf-8", newline="\n") as f:
        f.writelines(lines)
    say("%d libraries, %d files, and Libs/VERSIONS.txt" % (len(lines), len(writes)))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Pack an addon out of a commit, check it, and publish it.")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("pack", help="build the zip and release.json out of a commit")
    one.add_argument("--ref", required=True, help="a tag, or another name of a commit")
    one.add_argument("--out", required=True, help="the folder for the result")
    one.add_argument("--no-zip", action="store_true", help="write the folders of the package instead of the zip")
    one.add_argument("--libs", help="a folder like Libs/, for libraries that are not in the commit")
    one.set_defaults(run=pack)
    one = commands.add_parser("exam", help="compare our package with the zip of a release, file by file")
    one.add_argument("--tag", help="the release, or else the newest tag")
    one.add_argument("--zip", help="this zip instead of the one at GitHub")
    one.set_defaults(run=exam)
    one = commands.add_parser("publish", help="publish a tag to GitHub and the three sites")
    one.add_argument("--tag", default="", help="a dry run also takes a version to come, or nothing for the newest tag")
    one.add_argument("--dry-run", action="store_true", help="ask for the lists, print every call, send nothing")
    one.add_argument("--only", help="only these sites, with commas: github, " + ", ".join(SITES))
    one.set_defaults(run=publish)
    one = commands.add_parser("libs", help="put the libraries of .pkgmeta out of a release zip into Libs/")
    one.add_argument("--zip", required=True)
    one.set_defaults(run=libs)
    for command in commands.choices.values():
        command.add_argument("--repo", required=True, help="the folder of the addon")
    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except (Stop, Refused, Unknown, OSError, zipfile.BadZipFile) as e:
        say("STOP: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
