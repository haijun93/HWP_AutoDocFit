import 'package:flutter/material.dart';
import 'timemachine_api.dart';

/// 실시간 색인(앱을 닫아도 저장하면 바로 본문·위계 색인) 스위치와 상태 한 줄.
/// 상태를 알 수 없으면(예전 백엔드) 아무것도 보이지 않는다.
class RealtimeIndexTile extends StatefulWidget {
  const RealtimeIndexTile({super.key, required this.api, required this.value, required this.onChanged});
  final TimemachineApi api;
  final bool value;
  final ValueChanged<bool> onChanged;

  @override
  State<RealtimeIndexTile> createState() => _RealtimeIndexTileState();
}

class _RealtimeIndexTileState extends State<RealtimeIndexTile> {
  Map<String, Object?>? _status;

  @override
  void initState() {
    super.initState();
    _refresh();
  }

  Future<void> _refresh() async {
    try {
      final response = await widget.api.command('realtime_status');
      final raw = response['realtime'];
      if (mounted && raw is Map) setState(() => _status = Map<String, Object?>.from(raw));
    } catch (_) {
      // 상태를 못 읽으면 스위치를 보이지 않는다(다른 설정은 그대로 쓴다).
    }
  }

  @override
  Widget build(BuildContext context) {
    final status = _status;
    if (status == null) return const SizedBox.shrink();
    final usable = status['supported'] == true || widget.value;
    final line = usable ? '상태: ${status['text'] ?? '알 수 없음'}' : '설치한 앱에서만 켤 수 있습니다.';
    return SwitchListTile(
      key: const ValueKey('tm-realtime'),
      contentPadding: EdgeInsets.zero,
      title: const Text('저장하면 바로 색인 (앱을 닫아도)'),
      subtitle: Text('켜면 로그인할 때 작은 상주 작업이 시작되어, 저장한 문서의 본문·위계를 곧 색인합니다.\n$line',
          key: const ValueKey('tm-realtime-status')),
      value: widget.value,
      onChanged: usable ? widget.onChanged : null,
    );
  }
}
