import 'package:flutter/material.dart';

import '../../../data/wo_session.dart';
import '../../../theme/wo_tokens.dart';
import 'wealth_briefings_view.dart';
import 'wealth_config_page.dart';
import 'wealth_holdings_view.dart';
import 'wealth_overview_view.dart';
import 'wealth_signals_view.dart';

/// 家庭理财插件主壳：4 个 Tab —— 总览 / 持仓 / 估值信号 / 研报日志。
///
/// 任意 Tab 的增删改通过 [_tick] 通知其余页面静默刷新（不闪屏），
/// 右上角直达可自定义比例与规则阈值的配置页。
class WealthPage extends StatefulWidget {
  const WealthPage({super.key});

  @override
  State<WealthPage> createState() => _WealthPageState();
}

class _WealthPageState extends State<WealthPage>
    with SingleTickerProviderStateMixin {
  late final TabController _tabController;
  final ValueNotifier<int> _tick = ValueNotifier<int>(0);

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: 4, vsync: this);
  }

  void _bump() => _tick.value++;

  Future<void> _openConfig() async {
    final changed = await Navigator.of(context).push<bool>(
      MaterialPageRoute(builder: (_) => const WealthConfigPage()),
    );
    if (changed == true) {
      _bump();
      if (mounted) await WoScope.of(context).refresh();
    }
  }

  @override
  void dispose() {
    _tabController.dispose();
    _tick.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final wo = context.wo;
    return WoScaffold(
      backgroundColor: wo.bg,
      appBar: WoAppBar(
        title: const Text('家庭理财'),
        actions: [
          WoIconButton(
            tooltip: '配置比例与规则',
            icon: const Icon(Icons.tune_outlined),
            onPressed: _openConfig,
          ),
        ],
        bottom: TabBar(
          controller: _tabController,
          indicatorColor: wo.accent,
          isScrollable: false,
          tabs: const [
            Tab(text: '总览'),
            Tab(text: '持仓'),
            Tab(text: '估值信号'),
            Tab(text: '研报日志'),
          ],
        ),
      ),
      body: SafeArea(
        child: TabBarView(
          controller: _tabController,
          children: [
            WealthOverviewView(
              refreshSignal: _tick,
              onOpenConfig: _openConfig,
              onJumpToBriefings: () => _tabController.animateTo(3),
              onJumpToHoldings: () => _tabController.animateTo(1),
            ),
            WealthHoldingsView(
              refreshSignal: _tick,
              onChanged: _bump,
            ),
            WealthSignalsView(
              refreshSignal: _tick,
              onChanged: _bump,
            ),
            WealthBriefingsView(
              refreshSignal: _tick,
              onChanged: _bump,
            ),
          ],
        ),
      ),
    );
  }
}
