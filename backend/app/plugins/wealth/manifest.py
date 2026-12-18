"""Family wealth (家庭理财) plugin manifest — static metadata for the marketplace."""

from app.plugins.registry import DefaultLayout, Permission, PluginManifest

MANIFEST = PluginManifest(
    id="wealth",
    name="家庭理财",
    description_short="宽基配置、估值红绿灯与 AI 宏观简报",
    description_long=(
        "面向家庭的纪律化理财助手：自定义大类资产目标比例，统一穿透场内券商与场外基金持仓，"
        "支持持仓截图一键批量识别更新；自动追踪宽基估值分位、股债性价比与 QDII 溢价红线，"
        "联动记账与退休倒计时给出每月发薪日分配建议，并沉淀 AI 宏观新闻研报与投资决策日志。"
    ),
    emoji="📊",
    category="finance",
    color_token="wealth",
    version="0.1.0",
    publisher="Wo Studio",
    default_layout=DefaultLayout(cw=2, ch=2),
    permissions=(Permission(code="members.read", label="读取家庭成员列表"),),
    multi_instance=False,
    notification_types=("wealth_briefing_published", "wealth_signal_alert"),
)
