import re
from pathlib import PurePosixPath

from deepagents.backends import FilesystemBackend
from deepagents.backends.protocol import DeleteResult, EditResult, WriteResult


class VideoProjectBackend(FilesystemBackend):
    """只允许 Agent 写入课程契约列出的文本工程文件。"""

    writable_root = PurePosixPath("/video-project")
    _writable_files = frozenset(
        {
            writable_root / ".gitignore",
            writable_root / "build-report.md",
            writable_root / "hyperframes.json",
            writable_root / "index.html",
            writable_root / "meta.json",
            writable_root / "package.json",
        }
    )
    _scene_filename = re.compile(r"^scene-0[1-6]\.html$")

    @classmethod
    def _can_write(cls, file_path: str) -> bool:
        normalized = PurePosixPath("/" + file_path.lstrip("/"))
        return normalized in cls._writable_files or (
            normalized.parent == cls.writable_root / "compositions"
            and cls._scene_filename.fullmatch(normalized.name) is not None
        )

    @classmethod
    def _write_permission_error(cls, file_path: str) -> str:
        return (
            f"Permission denied: '{file_path}' is read-only. "
            "Only declared HyperFrames project files can be written."
        )

    def write(self, file_path: str, content: str) -> WriteResult:
        if not self._can_write(file_path):
            return WriteResult(error=self._write_permission_error(file_path))
        return super().write(file_path, content)

    def edit(
        self,
        file_path: str,
        old_string: str,
        new_string: str,
        replace_all: bool = False,
    ) -> EditResult:
        if not self._can_write(file_path):
            return EditResult(error=self._write_permission_error(file_path))
        return super().edit(file_path, old_string, new_string, replace_all)

    def delete(self, file_path: str) -> DeleteResult:
        if not self._can_write(file_path):
            return DeleteResult(error=self._write_permission_error(file_path))
        return super().delete(file_path)


class VideoRevisionBackend(VideoProjectBackend):
    """审核修改只能更新画面 HTML，不能碰音频和工程配置。"""

    @classmethod
    def _can_write(cls, file_path: str) -> bool:
        normalized = PurePosixPath("/" + file_path.lstrip("/"))
        if normalized == cls.writable_root / "index.html":
            return True
        return (
            normalized.suffix == ".html"
            and normalized.parent == cls.writable_root / "compositions"
        )

    @classmethod
    def _write_permission_error(cls, file_path: str) -> str:
        return (
            f"Permission denied: '{file_path}' is read-only during review. "
            "Only /video-project/index.html and "
            "/video-project/compositions/*.html can be changed."
        )


class VideoTechnicalRepairBackend(FilesystemBackend):
    """技术修复 Agent 只能看到当前工程，且不能改动诊断和冻结资产。"""

    _writable_suffixes = frozenset({".html", ".css", ".js", ".mjs", ".json"})
    _read_only_roots = frozenset({".repair", "assets", "output", "vendor"})

    @classmethod
    def _can_write(cls, file_path: str) -> bool:
        normalized = PurePosixPath("/" + file_path.lstrip("/"))
        if not normalized.parts or normalized == PurePosixPath("/"):
            return False
        first_part = normalized.parts[1] if len(normalized.parts) > 1 else ""
        return normalized in {
            PurePosixPath("/.gitignore"),
            PurePosixPath("/build-report.md"),
        } or (
            first_part not in cls._read_only_roots
            and normalized.suffix.lower() in cls._writable_suffixes
        )

    @staticmethod
    def _permission_error(file_path: str) -> str:
        return (
            f"Permission denied: '{file_path}' cannot be changed during technical "
            "repair. Frozen audio, output, vendor files and diagnostics are read-only."
        )

    def write(self, file_path: str, content: str) -> WriteResult:
        if not self._can_write(file_path):
            return WriteResult(error=self._permission_error(file_path))
        return super().write(file_path, content)

    def edit(
        self,
        file_path: str,
        old_string: str,
        new_string: str,
        replace_all: bool = False,
    ) -> EditResult:
        if not self._can_write(file_path):
            return EditResult(error=self._permission_error(file_path))
        return super().edit(file_path, old_string, new_string, replace_all)

    def delete(self, file_path: str) -> DeleteResult:
        if not self._can_write(file_path):
            return DeleteResult(error=self._permission_error(file_path))
        return super().delete(file_path)
