"""验证外观更新计划的范围、状态和代码入口。"""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main():
    current = (ROOT / "docs/features/customization-plan.md").read_text(encoding="utf-8")
    assert "日常开发版已接入播放墙" in current and "布局预设 → 自定义布局" in current
    assert "## 人工验收" in current
    for term in ("布局预设 → 自由绘制", "退出绘制", "独立弹幕栏跟随主播", "临时放大", "布局模板"):
        assert term in current, term
    for feature in ("弹幕格跟随", "组合恢复", "run.cmd --check-free-layout"):
        assert feature in current, feature
    assert "[历史计划](../archive/customization-plan-202610.md)" in current
    assert (ROOT / "docs/archive/customization-plan-202610.md").is_file()
    design = (ROOT / "docs/features/room-presets-design.md").read_text(encoding="utf-8")
    skin_doc = (ROOT / "docs/features/skins.md").read_text(encoding="utf-8")
    assert "archive/skins-implementation-202610.md" in skin_doc
    assert (ROOT / "docs/archive/skins-implementation-202610.md").is_file()
    assert "现有的“布局预设”弹层" in design and "直播间组合" in design
    for field in ("layout.ratios", "layout.danmaku_cell", "slots", "room_id", "volume", "muted", "audio_channel"):
        assert f"`{field}`" in design, field
    for requirement in ("实际分区比例", "空格子同样保存", "进入全屏前的原始状态",
                        "内置布局卡片仍只管理格子排布", "录制", "旧配置", "物理格位"):
        assert requirement in design, requirement
    print("PASS: current customization plan, acceptance and preset fields")


if __name__ == "__main__":
    main()
