import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:qfli_json/json/json_ohos_toolchain_archive.dart';
import 'package:qfli_studio_core/interop/interop_protocol.dart';
import 'package:qfli_studio_core/interop/interop_zip.dart';

Future<Uint8List> _zip(List<InteropPayloadFile> files) async {
  final directory = await Directory.systemTemp.createTemp('json-ohos-archive-');
  addTearDown(() => directory.delete(recursive: true));
  final path = await writePayloadZip(
    cacheDirectory: directory.path,
    sessionId: '0123456789abcdef0123456789abcdef',
    files: files,
  );
  return File(path).readAsBytes();
}

InteropPayloadFile _file(String path, String source) =>
    InteropPayloadFile(path: path, content: utf8.encode(source));

List<int> _centralOffsets(Uint8List bytes) {
  final data = ByteData.sublistView(bytes);
  final end = bytes.length - 22;
  expect(data.getUint32(end, Endian.little), 0x06054b50);
  var offset = data.getUint32(end + 16, Endian.little);
  final count = data.getUint16(end + 10, Endian.little);
  final result = <int>[];
  for (var index = 0; index < count; index++) {
    result.add(offset);
    offset +=
        46 +
        data.getUint16(offset + 28, Endian.little) +
        data.getUint16(offset + 30, Endian.little) +
        data.getUint16(offset + 32, Endian.little);
  }
  return result;
}

void _replaceName(Uint8List zip, int central, List<int> name) {
  final data = ByteData.sublistView(zip);
  expect(data.getUint16(central + 28, Endian.little), name.length);
  final local = data.getUint32(central + 42, Endian.little);
  zip.setRange(central + 46, central + 46 + name.length, name);
  zip.setRange(local + 30, local + 30 + name.length, name);
}

Uint8List _deflateZip(Uint8List original, List<int> compressed) {
  final source = ByteData.sublistView(original);
  final crc = source.getUint32(_centralOffsets(original).single + 16, Endian.little);
  final name = utf8.encode('data.json');
  final local = ByteData(30)
    ..setUint32(0, 0x04034b50, Endian.little)
    ..setUint16(4, 20, Endian.little)
    ..setUint16(6, 0x0800, Endian.little)
    ..setUint16(8, 8, Endian.little)
    ..setUint32(14, crc, Endian.little)
    ..setUint32(18, compressed.length, Endian.little)
    ..setUint32(22, 2, Endian.little)
    ..setUint16(26, name.length, Endian.little);
  final central = ByteData(46)
    ..setUint32(0, 0x02014b50, Endian.little)
    ..setUint16(4, 0x0314, Endian.little)
    ..setUint16(6, 20, Endian.little)
    ..setUint16(8, 0x0800, Endian.little)
    ..setUint16(10, 8, Endian.little)
    ..setUint32(16, crc, Endian.little)
    ..setUint32(20, compressed.length, Endian.little)
    ..setUint32(24, 2, Endian.little)
    ..setUint16(28, name.length, Endian.little)
    ..setUint32(38, 0x81a40000, Endian.little);
  final end = ByteData(22)
    ..setUint32(0, 0x06054b50, Endian.little)
    ..setUint16(8, 1, Endian.little)
    ..setUint16(10, 1, Endian.little)
    ..setUint32(12, central.lengthInBytes + name.length, Endian.little)
    ..setUint32(16, local.lengthInBytes + name.length + compressed.length, Endian.little);
  return (BytesBuilder()
        ..add(local.buffer.asUint8List())
        ..add(name)
        ..add(compressed)
        ..add(central.buffer.asUint8List())
        ..add(name)
        ..add(end.buffer.asUint8List()))
      .takeBytes();
}

void main() {
  test('decodes the actual accepted Core ZIP writer without extraction', () async {
    final zip = await _zip([
      _file('data.json', '{"emoji":"😀","value":null}'),
      _file('src/数据.json', '[true,1.25]'),
      _file('empty.json', ''),
    ]);
    final original = Uint8List.fromList(zip);
    final files = JsonOhosToolchainArchive.decode(zip);
    expect(files.map((file) => file['path']), [
      'data.json',
      'src/数据.json',
      'empty.json',
    ]);
    expect(
      utf8.decode(files[0]['bytes']! as Uint8List),
      '{"emoji":"😀","value":null}',
    );
    expect(utf8.decode(files[1]['bytes']! as Uint8List), '[true,1.25]');
    expect(files[2]['bytes'], isEmpty);
    expect(zip, orderedEquals(original));
  });

  test('accepts an empty archive and exact decoded byte boundary', () async {
    expect(JsonOhosToolchainArchive.decode(await _zip([])), isEmpty);
    final bytes = Uint8List(JsonOhosToolchainArchive.maximumDecodedBytes);
    final zip = await _zip([InteropPayloadFile(path: 'data.json', content: bytes)]);
    expect(
      JsonOhosToolchainArchive.decode(zip).single['bytes'],
      orderedEquals(bytes),
    );
  });

  test('rejects escape, hidden, noncanonical and control paths', () async {
    final original = await _zip([_file('data.json', '{}')]);
    for (final path in [
      '../a.json',
      '/bad.json',
      '.bad.json',
      'a//b.json',
      r'aa\b.json',
      ':bad.json',
      'bad\u0000.json',
      'bad\u007f.json',
    ]) {
      final zip = Uint8List.fromList(original);
      _replaceName(zip, _centralOffsets(zip).single, utf8.encode(path));
      expect(
        () => JsonOhosToolchainArchive.decode(zip),
        throwsFormatException,
        reason: path,
      );
    }
    final malformed = Uint8List.fromList(original);
    final name = utf8.encode('data.json')..[0] = 0xff;
    _replaceName(malformed, _centralOffsets(malformed).single, name);
    expect(() => JsonOhosToolchainArchive.decode(malformed), throwsFormatException);
  });

  test('rejects duplicate and ancestor file names', () async {
    final zip = await _zip([_file('data.json', '{}'), _file('mate.json', '[]')]);
    _replaceName(zip, _centralOffsets(zip)[1], utf8.encode('data.json'));
    expect(() => JsonOhosToolchainArchive.decode(zip), throwsFormatException);
    final collision = await _zip([
      _file('folder', '{}'),
      _file('folder/data.json', '{}'),
    ]);
    expect(() => JsonOhosToolchainArchive.decode(collision), throwsFormatException);
  });

  test('rejects symlinks, directories, encryption and unsupported codecs', () async {
    final original = await _zip([_file('data.json', '{}')]);
    for (final attributes in [0xa1ff0000, 0x41ff0000, 0x10]) {
      final zip = Uint8List.fromList(original);
      ByteData.sublistView(zip).setUint32(
        _centralOffsets(zip).single + 38,
        attributes,
        Endian.little,
      );
      expect(() => JsonOhosToolchainArchive.decode(zip), throwsFormatException);
    }
    for (final change in [(8, 6, 1), (10, 8, 99)]) {
      final zip = Uint8List.fromList(original);
      final data = ByteData.sublistView(zip);
      final central = _centralOffsets(zip).single;
      final local = data.getUint32(central + 42, Endian.little);
      data.setUint16(central + change.$1, change.$3, Endian.little);
      data.setUint16(local + change.$2, change.$3, Endian.little);
      expect(() => JsonOhosToolchainArchive.decode(zip), throwsFormatException);
    }
  });

  test('rejects CRC drift, local-name drift, truncation and trailing bytes', () async {
    final original = await _zip([_file('data.json', '{"value":true}')]);
    final crc = Uint8List.fromList(original);
    crc[_centralOffsets(crc).single + 16] ^= 1;
    expect(() => JsonOhosToolchainArchive.decode(crc), throwsFormatException);
    final name = Uint8List.fromList(original);
    name[30] ^= 1;
    expect(() => JsonOhosToolchainArchive.decode(name), throwsFormatException);
    expect(
      () => JsonOhosToolchainArchive.decode(
        Uint8List.sublistView(original, 0, original.length - 1),
      ),
      throwsFormatException,
    );
    expect(
      () => JsonOhosToolchainArchive.decode(Uint8List.fromList([...original, 0])),
      throwsFormatException,
    );
  });

  test('rejects count, claimed size, actual expansion and archive byte overflow', () async {
    final tooMany = await _zip([
      for (var index = 0; index < 65; index++) _file('file$index.json', '{}'),
    ]);
    expect(() => JsonOhosToolchainArchive.decode(tooMany), throwsFormatException);
    final original = await _zip([_file('data.json', 'x' * 100000)]);
    for (final claimed in [1, JsonOhosToolchainArchive.maximumDecodedBytes + 1]) {
      final zip = Uint8List.fromList(original);
      final data = ByteData.sublistView(zip);
      final central = _centralOffsets(zip).single;
      final local = data.getUint32(central + 42, Endian.little);
      data.setUint32(central + 24, claimed, Endian.little);
      data.setUint32(local + 22, claimed, Endian.little);
      expect(() => JsonOhosToolchainArchive.decode(zip), throwsFormatException);
    }
    expect(
      () => JsonOhosToolchainArchive.decode(
        Uint8List(JsonOhosToolchainArchive.maximumArchiveBytes + 1),
      ),
      throwsFormatException,
    );
  });

  test('requires BFINAL and exact deflate input consumption', () async {
    final original = await _zip([_file('data.json', '{}')]);
    const complete = [1, 2, 0, 0xfd, 0xff, 0x7b, 0x7d];
    expect(
      JsonOhosToolchainArchive.decode(_deflateZip(original, complete)).single['bytes'],
      orderedEquals(utf8.encode('{}')),
    );
    for (final stream in [
      [0, 2, 0, 0xfd, 0xff, 0x7b, 0x7d],
      [...complete, 0],
      [...complete, ...complete],
      [1, 2, 0, 0xfd, 0xff, 0x7b],
    ]) {
      expect(
        () => JsonOhosToolchainArchive.decode(_deflateZip(original, stream)),
        throwsFormatException,
      );
    }
  });
}
