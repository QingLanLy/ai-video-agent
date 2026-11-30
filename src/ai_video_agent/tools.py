from pathlib import Path
from langchain.tools import tool

PROJECT_ROOT = Path(__file__).resolve().parents[2]
COURSE_NOTE_PATH = PROJECT_ROOT / "data" / "course-introduction.txt"

@tool
def read_course_note() -> str:
    """读取课程项目说明，只能读取课程目录中的固定文本文件。"""
    try:
        return COURSE_NOTE_PATH.read_text(encoding="utf-8").strip()
    except FileNotFoundError as error: 
        raise RuntimeError(
            f"课程项目说明文件未找到，请确保 {COURSE_NOTE_PATH} 存在。"
        ) from error

@tool
def count_course_keyword(keyword: str) -> str:
    """统计课程项目说明中指定关键词的出现次数。"""
    try:
        note = COURSE_NOTE_PATH.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise RuntimeError(
            f"课程项目说明文件未找到，请确保 {COURSE_NOTE_PATH} 存在。"
        ) from error
    
    return f"关键词 '{keyword}' 出现了 {note.count(keyword)} 次。"