import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'json_ohos_toolchain_deflate.dart';

/// The bounded, regular-file ZIP carried by the accepted OHOS receiver API.
/// This decoder never extracts an entry or follows an archive path.
abstract final class JsonOhosToolchainArchive {
  static const maximumArchiveBytes = 512 * 1024;
  static const maximumDecodedBytes = 256 * 1024;
  static const maximumFiles = 64;

  static List<Map<String, Object>> decode(Uint8List bytes) {
    if (bytes.length > maximumArchiveBytes || bytes.length < 22) _invalid();
    final data = ByteData.sublistView(bytes);
    final end = _findEnd(data);
    final count = _u16(data, end + 10);
    final centralSize = _u32(data, end + 12);
    final centralOffset = _u32(data, end + 16);
    if (_u16(data, end + 4) != 0 ||
        _u16(data, end + 6) != 0 ||
        _u16(data, end + 8) != count ||
        count > maximumFiles ||
        centralOffset + centralSize != end) {
      _invalid();
    }
    final entries = <_Entry>[];
    final paths = <String>{};
    var cursor = centralOffset;
    var total = 0;
    for (var index = 0; index < count; index++) {
      if (cursor + 46 > end || _u32(data, cursor) != 0x02014b50) _invalid();
      final nameSize = _u16(data, cursor + 28);
      final extraSize = _u16(data, cursor + 30);
      final commentSize = _u16(data, cursor + 32);
      final next = cursor + 46 + nameSize + extraSize + commentSize;
      if (next > end) _invalid();
      final nameBytes = Uint8List.sublistView(
        bytes,
        cursor + 46,
        cursor + 46 + nameSize,
      );
      final path = utf8.decode(nameBytes, allowMalformed: false);
      if (!_validPath(path) || !paths.add(path)) _invalid();
      for (final previous in paths) {
        if (previous != path &&
            (previous.startsWith('$path/') || path.startsWith('$previous/'))) {
          _invalid();
        }
      }
      final flags = _u16(data, cursor + 8);
      final method = _u16(data, cursor + 10);
      final size = _u32(data, cursor + 24);
      final compressed = _u32(data, cursor + 20);
      final attributes = _u32(data, cursor + 38);
      final unixMode = attributes >> 16;
      final fileType = unixMode & 0xf000;
      total += size;
      if ((flags & ~0x0808) != 0 ||
          (method != 0 && method != 8) ||
          size > maximumDecodedBytes ||
          total > maximumDecodedBytes ||
          compressed > maximumArchiveBytes ||
          _u16(data, cursor + 34) != 0 ||
          (attributes & 0x10) != 0 ||
          (fileType != 0 && fileType != 0x8000)) {
        _invalid();
      }
      _checkExtra(data, cursor + 46 + nameSize, extraSize);
      entries.add(
        _Entry(
          path: path,
          name: nameBytes,
          flags: flags,
          method: method,
          crc: _u32(data, cursor + 16),
          size: size,
          compressed: compressed,
          offset: _u32(data, cursor + 42),
        ),
      );
      cursor = next;
    }
    if (cursor != end) _invalid();
    entries.sort((left, right) => left.offset.compareTo(right.offset));
    cursor = 0;
    final result = <Map<String, Object>>[];
    for (final entry in entries) {
      if (entry.offset != cursor ||
          cursor + 30 > centralOffset ||
          _u32(data, cursor) != 0x04034b50 ||
          _u16(data, cursor + 6) != entry.flags ||
          _u16(data, cursor + 8) != entry.method) {
        _invalid();
      }
      final nameSize = _u16(data, cursor + 26);
      final extraSize = _u16(data, cursor + 28);
      final start = cursor + 30 + nameSize + extraSize;
      final finish = start + entry.compressed;
      if (finish > centralOffset || nameSize != entry.name.length) _invalid();
      for (var index = 0; index < nameSize; index++) {
        if (bytes[cursor + 30 + index] != entry.name[index]) _invalid();
      }
      _checkExtra(data, cursor + 30 + nameSize, extraSize);
      final descriptor = (entry.flags & 8) != 0;
      if (!descriptor &&
          (_u32(data, cursor + 14) != entry.crc ||
              _u32(data, cursor + 18) != entry.compressed ||
              _u32(data, cursor + 22) != entry.size)) {
        _invalid();
      }
      if (descriptor) {
        for (final pair in [
          (14, entry.crc),
          (18, entry.compressed),
          (22, entry.size),
        ]) {
          final local = _u32(data, cursor + pair.$1);
          if (local != 0 && local != pair.$2) _invalid();
        }
      }
      final compressed = Uint8List.sublistView(bytes, start, finish);
      final Uint8List decoded;
      if (entry.method == 0) {
        decoded = Uint8List.fromList(compressed);
      } else {
        JsonOhosToolchainDeflate.validate(compressed, entry.size);
        final output = _BoundedBytes(entry.size);
        final decoder = ZLibDecoder(raw: true).startChunkedConversion(output);
        // Feed finite chunks. The sink refuses expansion before retaining it.
        for (var offset = 0; offset < compressed.length; offset += 1024) {
          final end = (offset + 1024).clamp(0, compressed.length);
          decoder.add(Uint8List.sublistView(compressed, offset, end));
        }
        decoder.close();
        decoded = output.takeBytes();
      }
      if (decoded.length != entry.size || _crc32(decoded) != entry.crc) _invalid();
      cursor = finish;
      if (descriptor) {
        if (_u32(data, cursor) == 0x08074b50) cursor += 4;
        if (cursor + 12 > centralOffset ||
            _u32(data, cursor) != entry.crc ||
            _u32(data, cursor + 4) != entry.compressed ||
            _u32(data, cursor + 8) != entry.size) {
          _invalid();
        }
        cursor += 12;
      }
      result.add({'path': entry.path, 'bytes': decoded});
    }
    if (cursor != centralOffset) _invalid();
    return result;
  }

  static int _findEnd(ByteData data) {
    final minimum = (data.lengthInBytes - 22 - 65535).clamp(0, data.lengthInBytes);
    for (var offset = data.lengthInBytes - 22; offset >= minimum; offset--) {
      if (_u32(data, offset) == 0x06054b50 &&
          offset + 22 + _u16(data, offset + 20) == data.lengthInBytes) {
        return offset;
      }
    }
    return _invalid();
  }

  static void _checkExtra(ByteData data, int start, int length) {
    final end = start + length;
    var offset = start;
    while (offset < end) {
      if (offset + 4 > end) _invalid();
      final id = _u16(data, offset);
      final size = _u16(data, offset + 2);
      // ZIP64, encryption and Unix link metadata are outside this payload.
      if (id == 1 || id == 0x0017 || id == 0x9901 || id == 0x000d) _invalid();
      offset += 4 + size;
      if (offset > end) _invalid();
    }
  }

  static bool _validPath(String path) =>
      path.isNotEmpty &&
      path.length <= 240 &&
      !path.contains(RegExp(r'[\\:\x00-\x1f\x7f]')) &&
      path.split('/').every(
        (part) => part.isNotEmpty && !part.startsWith('.'),
      );

  static int _u16(ByteData data, int offset) {
    if (offset < 0 || offset + 2 > data.lengthInBytes) _invalid();
    return data.getUint16(offset, Endian.little);
  }

  static int _u32(ByteData data, int offset) {
    if (offset < 0 || offset + 4 > data.lengthInBytes) _invalid();
    return data.getUint32(offset, Endian.little);
  }

  static int _crc32(Uint8List bytes) {
    var crc = 0xffffffff;
    for (final byte in bytes) {
      crc ^= byte;
      for (var bit = 0; bit < 8; bit++) {
        crc = (crc >> 1) ^ ((crc & 1) == 0 ? 0 : 0xedb88320);
      }
    }
    return (crc ^ 0xffffffff) & 0xffffffff;
  }

  static Never _invalid() => throw const FormatException('Invalid OHOS payload ZIP.');
}

class _Entry {
  const _Entry({
    required this.path,
    required this.name,
    required this.flags,
    required this.method,
    required this.crc,
    required this.size,
    required this.compressed,
    required this.offset,
  });

  final String path;
  final Uint8List name;
  final int flags;
  final int method;
  final int crc;
  final int size;
  final int compressed;
  final int offset;
}

class _BoundedBytes implements Sink<List<int>> {
  _BoundedBytes(this.maximum);

  final int maximum;
  final _bytes = BytesBuilder(copy: false);

  @override
  void add(List<int> bytes) {
    if (bytes.length > maximum - _bytes.length) {
      throw const FormatException('OHOS payload exceeds its decoded size.');
    }
    _bytes.add(bytes);
  }

  @override
  void close() {}

  Uint8List takeBytes() => _bytes.takeBytes();
}
