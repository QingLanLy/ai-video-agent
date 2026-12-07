from dataclasses import dataclass
from pathlib import Path
import re
import shutil
from uuid import uuid4


PROJECT_ROOT = Path(__file__).resolve().parents[3]
RUNS_ROOT = PROJECT_ROOT / "var" / "runs"
VIDEO_PROJECT_SKILL_SOURCE = (
    PROJECT_ROOT / "workspace" / "skills" / "video-project" / "SKILL.md"
)
RUN_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")


@dataclass(frozen=True)
class RunPaths:
    """一次业务运行会使用的全部路径。"""
    root: Path
    script: Path
    state: Path
    design: Path
    video_spec: Path
    audio_root: Path
    audio_manifest: Path
    video_project: Path
    preview: Path
    reports_root: Path
    review_root: Path
    sandbox_review_report: Path
    sandbox_render_report: Path
    final_video: Path
    skills: Path
    video_project_skill: Path
    
    def sandbox_review_attempt_report(self, attempt: int) -> Path:
        """返回某次审核沙箱的独立报告路径。"""

        if attempt < 1:
            raise ValueError("审核沙箱尝试次数必须大于 0")
        return self.reports_root / f"sandbox-review-attempt-{attempt}.json"

    def sandbox_render_attempt_report(self, attempt: int) -> Path:
        """返回某次最终渲染的独立报告路径。"""

        if attempt < 1:
            raise ValueError("沙箱渲染尝试次数必须大于 0")
        return self.reports_root / f"sandbox-render-attempt-{attempt}.json"

    def technical_error_report(self, failure_number: int) -> Path:
        """返回某次工程技术失败的诊断路径。"""

        if failure_number < 1:
            raise ValueError("技术失败序号必须大于 0")
        return self.reports_root / f"technical-error-{failure_number}.md"


def create_run_id() -> str:
    """创建业务目录所需要的run ID。注意，它不是Agent Server的Run ID。"""
    return uuid4().hex

def resolve_run_paths(run_id: str) -> RunPaths:
    """只允许解析程序生成的run_id:，防止路径逃逸。"""
    if not RUN_ID_PATTERN.fullmatch(run_id):
        raise ValueError("非法的业务run_id。")

    root = RUNS_ROOT / run_id

    return RunPaths(
        root=root,
        script=root / "script.md",
        state=root / "project-state.json",
        design=root / "design.md",
        video_spec=root / "video-spec.md",
        audio_root=root / "audio",
        audio_manifest=root / "audio-manifest.json",
        video_project=root / "video-project",
        preview=root / "video-project" / "output" / "preview.txt",
        reports_root=root / "reports",
        review_root=root / "review",
        sandbox_review_report=root / "reports" / "sandbox-review.json",
        sandbox_render_report=root / "reports" / "sandbox-render.json",
        final_video=root / "video-project" / "output" / "final.mp4",
        skills=root / "skills",
        video_project_skill=root / "skills" / "video-project" / "SKILL.md",
    )

def prepare_run_workspace(run_id: str) -> RunPaths:
    paths = resolve_run_paths(run_id)
    if paths.root.exists():
        raise FileExistsError(f"业务运行目录已存在: {paths.root}")
    if not VIDEO_PROJECT_SKILL_SOURCE.is_file():
        raise FileNotFoundError(f"缺少视频工程Skill:{VIDEO_PROJECT_SKILL_SOURCE}")
    paths.video_project_skill.parent.mkdir(parents=True)
    shutil.copy2(VIDEO_PROJECT_SKILL_SOURCE, paths.video_project_skill)
    return paths
