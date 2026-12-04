from pathlib import PurePosixPath

from deepagents.backends import FilesystemBackend
from deepagents.backends.protocol import DeleteResult, EditResult, WriteResult


class VideoProjectBackend(FilesystemBackend):
    """只允许 Agent 改写 /video-project/，其余工作区文件保持只读。"""

    writable_root = PurePosixPath("/video-project")

    @classmethod
    def _can_write(cls, file_path: str) -> bool:
        normalized = PurePosixPath("/" + file_path.lstrip("/"))
        return (
            normalized == cls.writable_root or cls.writable_root in normalized.parents
        )

    @classmethod
    def _write_permission_error(cls, file_path: str) -> str:
        return (
            f"Permission denied: '{file_path}' is read-only. "
            "Only /video-project/ can be written."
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
