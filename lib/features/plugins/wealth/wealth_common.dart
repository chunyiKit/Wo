import 'package:flutter/material.dart';

import '../../../data/api_client.dart';
import '../../../theme/wo_tokens.dart';

/// 家庭理财插件共享文案、颜色、红绿灯标签与金额格式化。

const wealthGreen = Color(0xFF2E9E5B);
const wealthDeepGreen = Color(0xFF1F7A45);
const wealthOrange = Color(0xFFD97706);

const legacyExitBucket = 'legacy_exit';
const satelliteIsolatedBucket = 'satellite_isolated';

const channelOptions = ['broker', 'alipay', 'bank', 'other'];
String channelLabel(String c) => switch (c) {
      'broker' => '场内券商',
      'alipay' => '支付宝/场外',
      'bank' => '银行固收',
      'other' => '其他渠道',
      _ => c,
    };

const shareClassOptions = ['etf', 'class_a', 'class_c', 'bond', 'stock', 'cash'];
String shareClassLabel(String s) => switch (s) {
      'etf' => '场内 ETF',
      'class_a' => '联接 A 类',
      'class_c' => '联接 C 类',
      'bond' => '债基/固收',
      'stock' => '个股',
      'cash' => '货基/活期',
      _ => s,
    };

const valuationKinds = [
  'cn_index',
  'dividend_index',
  'qdii_index',
  'gold',
  'legacy_sector',
];
String valuationKindLabel(String k) => switch (k) {
      'cn_index' => 'A股宽基',
      'dividend_index' => '红利/现金流',
      'qdii_index' => '海外 QDII',
      'gold' => '黄金避险',
      'legacy_sector' => '旧行业观察',
      _ => k,
    };

const decisionActionOptions = ['dca', 'buy', 'sell', 'rebalance', 'swap', 'hold'];
String decisionActionLabel(String a) => switch (a) {
      'dca' => '纪律定投',
      'buy' => '分批建仓',
      'sell' => '分批止盈',
      'rebalance' => '再平衡调仓',
      'swap' => '旧仓置换',
      'hold' => '持有观望',
      _ => a,
    };

String signalLabel(String s) => switch (s) {
      'deep_green' => '深绿·极度低估',
      'light_green' => '浅绿·低估定投',
      'yellow' => '黄灯·估值合理',
      'orange' => '橙灯·偏高暂缓',
      'red' => '红灯·高估止盈',
      _ => '待同步',
    };

String signalShortLabel(String s) => switch (s) {
      'deep_green' => '极度低估',
      'light_green' => '低估区',
      'yellow' => '合理区',
      'orange' => '偏高暂缓',
      'red' => '高估止盈',
      _ => '中性',
    };

Color signalColor(String s, WoColors wo) => switch (s) {
      'deep_green' => wealthDeepGreen,
      'light_green' => wealthGreen,
      'yellow' => wo.warning,
      'orange' => wealthOrange,
      'red' => wo.danger,
      _ => wo.fgDim,
    };

/// A 股红涨绿跌颜色。
Color pnlColor(double value, WoColors wo) {
  if (value > 0) return wo.danger;
  if (value < 0) return wealthGreen;
  return wo.fgMid;
}

String specialBucketLabel(String code) => switch (code) {
      legacyExitBucket => '旧仓过渡清理区',
      satelliteIsolatedBucket => '独立个股隔离仓',
      _ => code,
    };

String specialBucketEmoji(String code) => switch (code) {
      legacyExitBucket => '🔄',
      satelliteIsolatedBucket => '🎯',
      _ => '📦',
    };

String formatYuan(double v, {bool sign = false}) {
  final neg = v < 0;
  final abs = v.abs();
  final whole = abs == abs.roundToDouble();
  final body = _group(abs.toStringAsFixed(whole ? 0 : 2));
  final prefix = sign ? (neg ? '−' : '+') : (neg ? '−' : '');
  return '$prefix¥$body';
}

String formatWan(double v) {
  final abs = v.abs();
  if (abs >= 10000) {
    final w = v / 10000;
    return '${w.toStringAsFixed(2)}万';
  }
  return formatYuan(v);
}

String formatPct(double v, {bool sign = false}) {
  final prefix = sign && v > 0 ? '+' : '';
  return '$prefix${v.toStringAsFixed(2)}%';
}

String formatDateTimeShort(DateTime? dt) {
  if (dt == null) return '未同步';
  final m = dt.month.toString().padLeft(2, '0');
  final d = dt.day.toString().padLeft(2, '0');
  final h = dt.hour.toString().padLeft(2, '0');
  final min = dt.minute.toString().padLeft(2, '0');
  return '$m-$d $h:$min';
}

String wealthErrorMessage(Object error) => switch (error) {
      ApiException e => e.message,
      NetworkException e => e.message,
      _ => '操作失败，请稍后重试',
    };

void showWealthToast(BuildContext context, String message) {
  ScaffoldMessenger.of(context).showSnackBar(
    WoSnackBar(content: Text(message)),
  );
}

Widget signalBadge(BuildContext context, String level, {bool compact = false}) {
  final wo = context.wo;
  final color = signalColor(level, wo);
  final label = compact ? signalShortLabel(level) : signalLabel(level);
  return Container(
    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
    decoration: BoxDecoration(
      color: color.withValues(alpha: 0.14),
      borderRadius: BorderRadius.circular(999),
      border: Border.all(color: color.withValues(alpha: 0.35), width: 0.8),
    ),
    child: Text(
      label,
      style: TextStyle(
        color: color,
        fontSize: compact ? 11 : 12,
        fontWeight: FontWeight.w600,
      ),
    ),
  );
}

const fundamentalStatusOptions = ['healthy', 'watch', 'deteriorating'];

String fundamentalStatusLabel(String s) => switch (s) {
      'healthy' => '基本面稳健',
      'watch' => '基本面观察',
      'deteriorating' => '基本面走弱',
      _ => '基本面稳健',
    };

Color fundamentalStatusColor(String s, WoColors wo) => switch (s) {
      'healthy' => wealthGreen,
      'watch' => wealthOrange,
      'deteriorating' => wo.danger,
      _ => wealthGreen,
    };

Color alertSeverityColor(String severity, WoColors wo) => switch (severity) {
      'danger' => wo.danger,
      'warning' => wealthOrange,
      'success' => wealthGreen,
      _ => wo.accent,
    };

String alertKindLabel(String kind) => switch (kind) {
      'valuation_take_profit' => '估值止盈',
      'take_profit' => '目标止盈',
      'rebalance_take_profit' => '超配止盈',
      'drawdown_checkup' => '回撤体检',
      'stop_loss' => '基本面止损',
      _ => '风控提醒',
    };

Widget fundamentalBadge(
  BuildContext context,
  String status, {
  bool compact = false,
}) {
  final wo = context.wo;
  final color = fundamentalStatusColor(status, wo);
  return Container(
    padding: EdgeInsets.symmetric(
      horizontal: compact ? 6 : 8,
      vertical: compact ? 2 : 3,
    ),
    decoration: BoxDecoration(
      color: color.withValues(alpha: 0.14),
      borderRadius: BorderRadius.circular(compact ? 6 : 999),
      border: Border.all(color: color.withValues(alpha: 0.35), width: 0.7),
    ),
    child: Text(
      fundamentalStatusLabel(status),
      style: TextStyle(
        color: color,
        fontSize: compact ? 11 : 12,
        fontWeight: FontWeight.w600,
      ),
    ),
  );
}

/// 按资产大类给出默认止盈/风控参考线（用于持仓卡片与编辑页提示）。
({double? tp, double? sl}) defaultThresholdsForBucket(String bucket) =>
    switch (bucket) {
      'dividend_fcf' => (tp: 20, sl: -10),
      'cn_broad' || 'overseas_broad' => (tp: 30, sl: -15),
      'gold' => (tp: 25, sl: -15),
      legacyExitBucket => (tp: null, sl: -20),
      satelliteIsolatedBucket => (tp: 40, sl: -35),
      _ when bucket.startsWith('custom_') => (tp: 30, sl: -20),
      _ => (tp: 30, sl: -15),
    };

String _group(String numText) {
  final dot = numText.indexOf('.');
  final intPart = dot == -1 ? numText : numText.substring(0, dot);
  final frac = dot == -1 ? '' : numText.substring(dot);
  final buf = StringBuffer();
  for (var i = 0; i < intPart.length; i++) {
    if (i > 0 && (intPart.length - i) % 3 == 0) buf.write(',');
    buf.write(intPart[i]);
  }
  return '$buf$frac';
}
