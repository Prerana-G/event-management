import hashlib
import io
import os
import socket
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench.patch_apply import ApplyError, STORE, REVISION, apply_verified, inspect_branches, inspect_target, make_patch, verified_digest
from workbench import candidate_sandbox as box
from workbench.mock_profile import MOCK

CSS = "frontend/src/styles.css"


def copy_baseline(directory):
    directory.mkdir()
    archive = subprocess.check_output(["git", "-C", str(MOCK), "archive", REVISION])
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        files.extractall(directory, filter="data")


class ApplyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo = self.root / "target"
        subprocess.run(["git", "clone", "--quiet", "--no-hardlinks", str(MOCK), str(self.repo)], check=True)
        self.git("switch", "--quiet", "-c", "review-only", REVISION)
        self.checkout = self.root / "checkout"
        copy_baseline(self.checkout)
        self.old = (self.checkout / STORE).read_text()
        (self.checkout / STORE).write_text(self.old.replace("elif owner:", "if owner:"))
        self.css = (self.checkout / CSS).read_text()
        (self.checkout / CSS).write_text(self.css + "\n/* UI verification fixture */\n")
        self.diff = self.root / "patch.diff"
        self.diff.write_bytes(make_patch(self.repo, self.checkout))
        self.digest = hashlib.sha256(self.diff.read_bytes()).hexdigest()
        self.target = self.branches()["review-only"]

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), "-c", "user.name=Fixture",
                                        "-c", "user.email=fixture@example.invalid", *args])

    def branches(self):
        return {b["branch"]: b for b in inspect_branches(self.repo, attempt=self.root)["branches"]}

    def apply(self):
        apply_verified(self.repo, self.root, REVISION[:12], self.digest, self.target)

    def test_multilayer_patch_preserves_unrelated_index_and_working_edits(self):
        note = self.repo / "notes.txt"
        note.write_text("staged")
        self.git("add", "notes.txt")
        note.write_text("still editing")
        (self.repo / STORE).write_text(self.old + "\n# existing unrelated local edit\n")
        index = (self.repo / ".git/index").read_bytes()
        self.assertEqual(verified_digest(self.repo, self.root), self.digest)
        with patch.dict(os.environ, {"GIT_DIR": str(MOCK / ".git"), "GIT_INDEX_FILE": "/not-an-index"}):
            self.apply()
        self.assertEqual((self.repo / ".git/index").read_bytes(), index)
        self.assertEqual(self.branches()["review-only"], self.target)
        self.assertEqual((self.repo / CSS).read_bytes(), (self.checkout / CSS).read_bytes())
        self.assertIn("# existing unrelated local edit", (self.repo / STORE).read_text())
        self.assertEqual(note.read_text(), "still editing")

    def test_conflict_and_staged_edit_refuse_whole_patch(self):
        (self.repo / STORE).write_text(self.old.replace("elif owner:", "elif owner and status:"))
        with self.assertRaisesRegex(ApplyError, STORE):
            self.apply()
        self.assertEqual((self.repo / CSS).read_text(), self.css)
        self.git("add", STORE)
        with self.assertRaisesRegex(ApplyError, "staged"):
            self.apply()

    def test_patch_and_candidate_must_match_verified_digest(self):
        self.diff.write_bytes(self.diff.read_bytes() + b"unverified")
        with self.assertRaises(ApplyError):
            verified_digest(self.repo, self.root)
        (self.checkout / CSS).write_text(self.css + "\n/* new unverified edit */\n")
        self.diff.write_bytes(make_patch(self.repo, self.checkout))
        with self.assertRaisesRegex(ApplyError, "reviewed diff"):
            self.apply()

    def test_symlink_and_git_content_filters_are_not_applied(self):
        (self.repo / ".gitattributes").write_text(f"{STORE} filter=not-a-demo-filter\n")
        with self.assertRaisesRegex(ApplyError, "content filter"):
            self.apply()
        dst = self.repo / CSS
        dst.unlink()
        dst.symlink_to(self.checkout / CSS)
        with self.assertRaisesRegex(ApplyError, CSS):
            self.apply()

    def test_changed_branch_requires_fresh_preview(self):
        self.git("switch", "--quiet", "-c", "another")
        with self.assertRaisesRegex(ApplyError, "branch or revision changed"):
            self.apply()

    def test_local_only_switch_compatible_diverged_target_without_staging(self):
        self.git("switch", "-qc", "fix/local")
        (self.repo / "readme-note.txt").write_text("unrelated change")
        self.git("add", "readme-note.txt")
        self.git("commit", "-qm", "Unrelated change")
        self.git("switch", "-q", "review-only")
        self.assertNotIn("origin/main", self.branches())
        self.target = self.branches()["fix/local"]
        self.assertEqual((self.target["mode"], self.target["reason"]), ("switch", ""))
        self.assertEqual(inspect_target(self.repo)["branch"], "review-only")
        self.apply()
        self.assertEqual(inspect_target(self.repo)["branch"], "fix/local")
        self.assertEqual(self.git("diff", "--cached", "--name-only"), b"")
        self.assertEqual((self.repo / STORE).read_bytes(), (self.checkout / STORE).read_bytes())

    def test_switch_refuses_dirty_current_and_incompatible_commit_before_mutation(self):
        self.git("switch", "-qc", "differs")
        (self.repo / CSS).write_text(self.css + "\n/* committed branch edit */\n")
        self.git("commit", "-qam", "Different CSS")
        self.git("switch", "-q", "review-only")
        self.target = self.branches()["differs"]
        self.assertIn("differ", self.target["reason"])
        with self.assertRaisesRegex(ApplyError, "differ"):
            self.apply()
        self.target = self.branches()["main"]
        (self.repo / "todo").write_text("untracked note")
        self.assertIn("local changes", self.branches()["main"]["reason"])
        with self.assertRaisesRegex(ApplyError, "local changes"):
            self.apply()
        self.assertEqual(inspect_target(self.repo)["branch"], "review-only")
        self.assertEqual((self.repo / "todo").read_text(), "untracked note")

    def test_linked_worktree_apply_does_not_switch_workspace_or_trust_supplied_path(self):
        linked = self.root / "linked tree"
        self.git("worktree", "add", "-q", str(linked), "main")
        (self.repo / "unrelated").write_text("keep")
        self.target = self.branches()["main"]
        self.assertEqual((self.target["mode"], self.target["repo"]), ("linked", str(linked)))
        target = self.target
        self.target = dict(target, repo=str(self.repo))
        with self.assertRaisesRegex(ApplyError, "changed"):
            self.apply()
        self.target = target
        self.apply()
        self.assertEqual((linked / CSS).read_bytes(), (self.checkout / CSS).read_bytes())
        self.assertEqual((self.repo / CSS).read_text(), self.css)
        self.assertEqual(self.git("branch", "--show-current").strip(), b"review-only")

    def test_clean_switch_does_not_overwrite_an_ignored_local_file(self):
        self.git("switch", "-qc", "tracks-local-file")
        config = self.repo / "local-settings"
        config.write_text("branch version")
        self.git("add", "local-settings")
        self.git("commit", "-qm", "Track settings in fixture")
        self.git("switch", "-q", "review-only")
        with (self.repo / ".git/info/exclude").open("a") as ignore:
            ignore.write("\n/local-settings\n")
        config.write_text("existing private settings")
        self.target = self.branches()["tracks-local-file"]
        with self.assertRaisesRegex(ApplyError, "safely switch"):
            self.apply()
        self.assertEqual(config.read_text(), "existing private settings")
        self.assertEqual(self.git("branch", "--show-current").strip(), b"review-only")

    def test_locked_linked_worktree_and_unrelated_refs_are_never_targets(self):
        linked = self.root / "linked"
        self.git("worktree", "add", "-q", str(linked), "main")
        self.git("worktree", "lock", str(linked))
        self.target = self.branches()["main"]
        self.assertIn("locked", self.target["reason"])
        with self.assertRaisesRegex(ApplyError, "locked"):
            self.apply()
        self.target = dict(self.target, branch="origin/main")
        with self.assertRaisesRegex(ApplyError, "changed"):
            self.apply()


@unittest.skipUnless(os.environ.get("DEFECT_BROWSER_TEST") == "1", "opt-in: macOS candidate isolation")
class CandidateIsolationTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_build_tests_and_local_service(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            checkout = root / "checkout"
            copy_baseline(checkout)
            await box.build(checkout, MOCK, root)
            self.assertIn("passed", await box.suite(checkout, MOCK, root))
            async with box.serve(checkout, MOCK) as url:
                self.assertTrue(url.startswith("http://127.0.0.1:"))

    async def test_candidate_cannot_read_sibling_write_source_or_connect_to_localhost(self):
        with tempfile.TemporaryDirectory() as d, socket.socket() as sock:
            root = Path(d).resolve()
            checkout = root / "checkout"
            copy_baseline(checkout)
            scratch = root / "scratch"
            scratch.mkdir()
            secret = root / "outside.txt"
            secret.write_text("test fixture only")
            sock.bind(("127.0.0.1", 0))
            sock.listen()
            check = ("import socket,sys\nfrom pathlib import Path\n"
                     "for action in [lambda: Path(sys.argv[1]).read_text(), "
                     "lambda: Path('backend/app.py').open('a'), "
                     "lambda: socket.create_connection(('127.0.0.1',int(sys.argv[2])),.5)]:\n"
                     " try: action()\n except PermissionError: continue\n else: sys.exit('operation unexpectedly allowed')\n"
                     "print('denied')\n")
            log = root / "check.log"
            await box._logged(checkout, scratch, MOCK, ["-c", check, str(secret), str(sock.getsockname()[1])], log)
            self.assertIn("denied", log.read_text())
