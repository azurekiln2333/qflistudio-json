// qfli-toolchain/1 JSON adapter. Build/test only in GitHub Actions.
// Next verifies the installed snapshot. This executable validates and echoes
// correlation, never infers a manifest hash or accepts a runtime path override.
#include <nlohmann/json.hpp>
#include <picosha2.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <chrono>
#include <csignal>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <dirent.h>
#include <fcntl.h>
#include <limits>
#include <poll.h>
#include <set>
#include <stdexcept>
#include <string>
#include <string_view>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#include <utility>
#include <vector>

namespace {
using Json = nlohmann::json;
using Clock = std::chrono::steady_clock;
constexpr std::size_t kEnvelopeBytes = 65536;
constexpr std::size_t kSourceBytes = 2097152;
// Section 4.2 fixes the aggregate delivered artifact budget at 33554432 bytes.
// Diagnostics share this quota with the complete formatted document.
constexpr std::size_t kArtifactBytes = 33554432;
constexpr std::size_t kPathBytes = 4096;
constexpr std::size_t kRelativePathBytes = 240;
constexpr char kProtocol[] = "qfli-toolchain/1";
constexpr char kReject[] = "JSON driver rejected an untrusted request.\n";
volatile sig_atomic_t interrupted = 0;
void onSignal(int signal) { interrupted = signal; }

struct CleanupUnconfirmed : std::runtime_error {
  CleanupUnconfirmed() : std::runtime_error("Worker cleanup was not confirmed.") {}
};
struct Failure : std::runtime_error {
  std::string code;
  int status;
  Failure(std::string token, const char* text, int value = 2)
      : std::runtime_error(text), code(std::move(token)), status(value) {}
};
[[noreturn]] void fail(const char* code, const char* message, int status = 2) {
  throw Failure(code, message, status);
}

class Fd {
 public:
  explicit Fd(int value = -1) : value_(value) {}
  ~Fd() { reset(); }
  Fd(const Fd&) = delete;
  Fd& operator=(const Fd&) = delete;
  Fd(Fd&& other) noexcept : value_(other.release()) {}
  Fd& operator=(Fd&& other) noexcept {
    if (this != &other) reset(other.release());
    return *this;
  }
  int get() const { return value_; }
  int release() { int value = value_; value_ = -1; return value; }
  void reset(int value = -1) { if (value_ >= 0) close(value_); value_ = value; }
 private:
  int value_;
};

bool utf8(std::string_view text) {
  for (std::size_t i = 0; i < text.size();) {
    const auto a = static_cast<unsigned char>(text[i++]);
    if (a < 0x80) continue;
    unsigned count = 0;
    std::uint32_t point = 0;
    std::uint32_t minimum = 0;
    if (a >= 0xc2 && a <= 0xdf) { count = 1; point = a & 0x1fU; minimum = 0x80; }
    else if (a >= 0xe0 && a <= 0xef) { count = 2; point = a & 0x0fU; minimum = 0x800; }
    else if (a >= 0xf0 && a <= 0xf4) { count = 3; point = a & 0x07U; minimum = 0x10000; }
    else return false;
    if (count > text.size() - i) return false;
    for (unsigned j = 0; j < count; ++j) {
      const auto b = static_cast<unsigned char>(text[i++]);
      if ((b & 0xc0U) != 0x80U) return false;
      point = (point << 6U) | (b & 0x3fU);
    }
    if (point < minimum || point > 0x10ffff || (point >= 0xd800 && point <= 0xdfff)) return false;
  }
  return true;
}

// A SAX pre-pass rejects duplicates (including escaped spellings) and bounds
// nesting before the DOM is allocated. nlohmann performs strict UTF-8/escapes.
struct ClosedSax : nlohmann::json_sax<Json> {
  struct Frame { bool object; std::set<std::string> keys; };
  std::vector<Frame> stack;
  bool null() override { return true; }
  bool boolean(bool) override { return true; }
  bool number_integer(number_integer_t) override { return true; }
  bool number_unsigned(number_unsigned_t) override { return true; }
  bool number_float(number_float_t, const string_t&) override { return true; }
  bool string(string_t&) override { return true; }
  bool binary(binary_t&) override { return false; }
  bool start_object(std::size_t) override { return push(true); }
  bool start_array(std::size_t) override { return push(false); }
  bool push(bool object) {
    if (stack.size() >= 32) return false;
    stack.push_back({object, {}});
    return true;
  }
  bool key(string_t& key) override {
    return !stack.empty() && stack.back().object && stack.back().keys.insert(key).second;
  }
  bool end_object() override { stack.pop_back(); return true; }
  bool end_array() override { stack.pop_back(); return true; }
  bool parse_error(std::size_t, const std::string&, const nlohmann::detail::exception&) override { return false; }
};
Json parse(const std::string& bytes) {
  ClosedSax sax;
  if (bytes.empty() || bytes.size() > kEnvelopeBytes || !utf8(bytes) ||
      bytes.compare(0, 3, "\xef\xbb\xbf") == 0 || !Json::sax_parse(bytes, &sax)) fail("protocol_error", "Invalid JSON envelope.");
  return Json::parse(bytes);
}
bool keys(const Json& object, std::initializer_list<const char*> required,
          std::initializer_list<const char*> optional = {}) {
  if (!object.is_object()) return false;
  for (const char* name : required) if (!object.contains(name)) return false;
  for (const auto& entry : object.items()) {
    bool known = false;
    for (const char* name : required) if (entry.key() == name) known = true;
    for (const char* name : optional) if (entry.key() == name) known = true;
    if (!known) return false;
  }
  return true;
}
bool hex(const Json& value, std::size_t length) {
  if (!value.is_string()) return false;
  const auto& text = value.get_ref<const std::string&>();
  return text.size() == length && text.find_first_not_of("0123456789abcdef") == std::string::npos;
}
bool packageName(const Json& value) {
  if (!value.is_string()) return false;
  const auto& text = value.get_ref<const std::string&>();
  // Amendment 5 counts the complete JSON-decoded ASCII value, never the raw
  // escaped spelling. No per-segment bound, case folding or identity inference.
  if (text.size() < 3 || text.size() > 223) return false;
  bool first = true, dot = false;
  for (char c : text) {
    if (c == '.') { if (first) return false; first = true; dot = true; continue; }
    const bool letter = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
    if (!letter && (first || !((c >= '0' && c <= '9') || c == '_'))) return false;
    first = false;
  }
  return dot && !first;
}
bool versionCode(const Json& value) {
  if (!value.is_string()) return false;
  const auto& text = value.get_ref<const std::string&>();
  return !text.empty() && text.size() <= 19 && text[0] != '0' &&
      text.find_first_not_of("0123456789") == std::string::npos &&
      (text.size() < 19 || text <= "9223372036854775807");
}
// The compiled ABI is the only ABI this executable can serve. Amendment 3
// makes a supported-but-different ABI an invalid lease, so it rejects before
// correlation with the fixed preaccept tuple instead of a correlated error.
// The check reads the true compiled architecture, so an Android arm64/x86_64
// build and the same-architecture hosted Linux build admit the same lease. A
// foreign Android UID still needs separate evidence that this gate cannot give.
const char* compiledAbi() {
#if defined(__aarch64__)
  return "arm64-v8a";
#elif defined(__x86_64__)
  return "x86_64";
#else
  return nullptr;
#endif
}
bool leaseValid(const Json& lease) {
  if (!keys(lease, {"packageName", "longVersionCode", "abi", "manifestSha256"}) ||
      !packageName(lease["packageName"]) || !versionCode(lease["longVersionCode"]) ||
      !(lease["abi"] == "arm64-v8a" || lease["abi"] == "x86_64") || !hex(lease["manifestSha256"], 64))
    return false;
  const char* abi = compiledAbi();
  // An architecture this executable was not compiled for admits no lease.
  return abi != nullptr && lease["abi"] == abi;
}
std::uint64_t integer(const Json& value, std::uint64_t max, const char* code = "bad_request", int status = 2) {
  if (!value.is_number_integer() || (value.is_number_integer() && !value.is_number_unsigned() &&
      value.get<std::int64_t>() < 0)) fail(code, "Invalid integer field.", status);
  const auto number = value.get<std::uint64_t>();
  if (number > max) fail(code, "Integer field exceeds its limit.", status);
  return number;
}

// `allowParent` applies only to absolute paths the caller then anchors with a
// relative handle. A leading `..` may climb towards `/`, never above it.
bool pathValid(std::string_view path, bool absolute, std::size_t limit, bool allowParent = false) {
  if (path.empty() || path.size() > limit || !utf8(path) || (path[0] == '/') != absolute) return false;
  if (absolute && path == "/") return true;
  std::size_t start = absolute ? 1 : 0;
  while (start < path.size()) {
    const auto slash = path.find('/', start);
    const auto end = slash == std::string::npos ? path.size() : slash;
    const auto part = path.substr(start, end - start);
    if (part.empty() || part == "." || (part == ".." && !(allowParent && absolute))) return false;
    for (unsigned char c : part) if (c < 32 || c == 127 || c == '\\' || c == ':') return false;
    if (end == path.size()) return true;
    start = end + 1;
  }
  return false;
}
std::string pathField(const Json& object, const char* name, bool absolute = true,
                      std::size_t limit = kPathBytes) {
  if (!object[name].is_string()) fail("bad_request", "Path must be a string.");
  auto value = object[name].get<std::string>();
  if (!pathValid(value, absolute, limit)) fail("bad_request", "Path is not canonical.");
  return value;
}
struct stat info(int fd) {
  struct stat result {};
  if (fd < 0 || fstat(fd, &result) != 0) fail("bad_request", "Cannot inspect a required file.");
  return result;
}
bool same(const struct stat& a, const struct stat& b) { return a.st_dev == b.st_dev && a.st_ino == b.st_ino; }
bool unchanged(const struct stat& a, const struct stat& b) {
  return same(a, b) && a.st_size == b.st_size && a.st_mode == b.st_mode &&
      a.st_uid == b.st_uid && a.st_nlink == b.st_nlink &&
      a.st_mtim.tv_sec == b.st_mtim.tv_sec && a.st_mtim.tv_nsec == b.st_mtim.tv_nsec &&
      a.st_ctim.tv_sec == b.st_ctim.tv_sec && a.st_ctim.tv_nsec == b.st_ctim.tv_nsec;
}
void ownedDirectory(int fd, bool privateMode) {
  const auto value = info(fd);
  if (!S_ISDIR(value.st_mode) || value.st_uid != geteuid() ||
      (privateMode ? (value.st_mode & 07777) != 0700 : (value.st_mode & 0022) != 0))
    fail("bad_request", "Directory is not safely owned.");
}
void ownedFile(int fd, bool privateMode) {
  const auto value = info(fd);
  if (!S_ISREG(value.st_mode) || value.st_uid != geteuid() || value.st_nlink != 1 ||
      (privateMode ? (value.st_mode & 07777) != 0600 : (value.st_mode & 06022) != 0))
    fail("bad_request", "File is not a safely owned regular file.");
}
Fd duplicate(int fd) {
  Fd result(fcntl(fd, F_DUPFD_CLOEXEC, 3));
  if (result.get() < 0) fail("internal", "Cannot retain a file handle.", 70);
  return result;
}
Fd directory(const std::string& path) {
  if (!pathValid(path, true, kPathBytes, true)) fail("bad_request", "Directory path is not canonical.");
  // Android permits traversal of /data without granting directory listing.
  // O_PATH anchors ancestors without requiring read access or following links.
  Fd current(open("/", O_PATH | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW));
  for (std::size_t start = 1; start < path.size();) {
    const auto slash = path.find('/', start);
    const auto end = slash == std::string::npos ? path.size() : slash;
    const auto component = path.substr(start, end - start);
    // A relative `..` walks the handle back one ancestor: no link is followed.
    // Only absolute canonical sources (request path, cwd) reach this branch.
    Fd next(openat(current.get(), component.c_str(), O_PATH | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW));
    if (next.get() < 0) fail("bad_request", "Directory traversal was refused.");
    current = std::move(next);
    start = end + 1;
  }
  return current;
}
bool withinDirectory(int child, int ancestor) {
  const auto target = info(ancestor);
  auto current = duplicate(child);
  for (std::size_t depth = 0; depth <= kPathBytes; ++depth) {
    const auto here = info(current.get());
    if (same(here, target)) return true;
    Fd parent(openat(current.get(), "..", O_PATH | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW));
    if (same(here, info(parent.get()))) return false;
    current = std::move(parent);
  }
  fail("bad_request", "Directory ancestry exceeds its bound.");
}
Fd relativeFile(int root, const std::string& path) {
  if (!pathValid(path, false, kRelativePathBytes)) fail("bad_request", "Relative path is not canonical.");
  auto current = duplicate(root);
  std::size_t start = 0;
  for (;;) {
    const auto slash = path.find('/', start);
    if (slash == std::string::npos) {
      // O_NONBLOCK ensures a FIFO is never allowed to stall before fstat.
      Fd file(openat(current.get(), path.substr(start).c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK));
      ownedFile(file.get(), false);
      return file;
    }
    Fd next(openat(current.get(), path.substr(start, slash - start).c_str(),
                   O_PATH | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW));
    ownedDirectory(next.get(), false);
    current = std::move(next);
    start = slash + 1;
  }
}
bool directoryContainsOnly(int fd, const char* permitted, const char* second = nullptr) {
  // openat(".") obtains a separate directory offset, unlike dup().
  Fd copy(openat(fd, ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC));
  DIR* stream = fdopendir(copy.release());
  if (!stream) fail("internal", "Cannot inspect an output directory.", 70);
  bool empty = true;
  errno = 0;
  while (const auto* entry = readdir(stream)) {
    if (std::strcmp(entry->d_name, ".") && std::strcmp(entry->d_name, "..") &&
        (!permitted || std::strcmp(entry->d_name, permitted)) &&
        (!second || std::strcmp(entry->d_name, second))) empty = false;
  }
  const int error = errno;
  closedir(stream);
  if (error) fail("internal", "Cannot inspect an output directory.", 70);
  return empty;
}
bool emptyDirectory(int fd) { return directoryContainsOnly(fd, nullptr); }
std::string readFile(int fd, std::size_t maximum, const char* code = "payload_too_large", int overflowStatus = 3) {
  const auto before = info(fd);
  if (before.st_size < 0 || static_cast<std::uint64_t>(before.st_size) > maximum)
    fail(code, "File exceeds its byte limit.", overflowStatus);
  std::string result;
  std::array<char, 8192> buffer {};
  for (;;) {
    const auto count = read(fd, buffer.data(), buffer.size());
    if (count < 0 && errno == EINTR) continue;
    if (count < 0) fail("bad_request", "Cannot read a required regular file.");
    if (!count) break;
    const auto size = static_cast<std::size_t>(count);
    if (size > maximum - result.size()) fail(code, "File exceeds its byte limit.", overflowStatus);
    result.append(buffer.data(), size);
  }
  const auto after = info(fd);
  if (!unchanged(before, after) || after.st_size < 0 ||
      static_cast<std::uint64_t>(after.st_size) != result.size())
    fail("payload_integrity", "File changed during its bounded read.");
  return result;
}

struct Events {
  std::string session;
  Clock::time_point writeDeadline;
  std::uint64_t sequence = 0;
  std::size_t bytes = 0;
  bool terminal = false;
  void emit(const char* kind, Json extra) {
    if (terminal) fail("internal", "Attempted a post-terminal event.", 70);
    extra["protocol"] = kProtocol;
    extra["sessionId"] = session;
    extra["seq"] = ++sequence;
    extra["event"] = kind;
    const auto line = extra.dump() + "\n";
    if (line.size() > kEnvelopeBytes || sequence > 8192 || line.size() > 1048576 - bytes)
      fail("output_limit", "Public event budget exceeded.", 4);
    bytes += line.size();
    std::size_t offset = 0;
    while (offset < line.size()) {
      if (Clock::now() >= writeDeadline) fail("timeout", "Protocol writer deadline expired.", 124);
      const auto count = write(STDOUT_FILENO, line.data() + offset, line.size() - offset);
      if (count > 0) { offset += static_cast<std::size_t>(count); continue; }
      if (count < 0 && errno == EINTR) continue;
      if (count < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
        pollfd ready {STDOUT_FILENO, POLLOUT, 0};
        if (poll(&ready, 1, 25) >= 0 || errno == EINTR) continue;
      }
      fail("internal", "Protocol output pipe failed.", 70);
    }
    if (!std::strcmp(kind, "done") || !std::strcmp(kind, "error")) terminal = true;
  }
  int error(const Failure& error) {
    emit("error", {{"code", error.code}, {"text", error.what()},
                  {"exitCode", error.status}, {"outputTruncated", false}});
    return error.status;
  }
};

std::string ownExecutable() {
  std::array<char, 4097> bytes {};
  const auto count = readlink("/proc/self/exe", bytes.data(), bytes.size() - 1);
  if (count <= 0 || static_cast<std::size_t>(count) >= bytes.size() - 1)
    fail("toolchain_unavailable", "Cannot establish the installed driver path.", 70);
  const std::string path(bytes.data(), static_cast<std::size_t>(count));
  if (!pathValid(path, true, kPathBytes)) fail("toolchain_unavailable", "Installed driver path is unsafe.", 70);
  return path;
}
std::string randomName() {
  Fd random(open("/dev/urandom", O_RDONLY | O_CLOEXEC | O_NOFOLLOW));
  std::array<unsigned char, 16> bytes {};
  std::size_t offset = 0;
  while (offset < bytes.size()) {
    const auto count = read(random.get(), bytes.data() + offset, bytes.size() - offset);
    if (count < 0 && errno == EINTR) continue;
    if (count <= 0) fail("internal", "Cannot obtain session randomness.", 70);
    offset += static_cast<std::size_t>(count);
  }
  const char* alphabet = "0123456789abcdef";
  std::string name = "json-";
  for (const auto byte : bytes) { name += alphabet[byte >> 4U]; name += alphabet[byte & 15U]; }
  return name;
}
void nonblocking(int fd) {
  const int flags = fcntl(fd, F_GETFL);
  if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) != 0)
    fail("internal", "Cannot configure a bounded pipe.", 70);
}
struct Pipe {
  Fd readEnd, writeEnd;
  Pipe() {
    int pair[2];
    if (pipe2(pair, O_CLOEXEC) != 0) fail("internal", "Cannot create a worker pipe.", 70);
    readEnd.reset(pair[0]); writeEnd.reset(pair[1]);
  }
};
struct Child {
  pid_t pid = -1;
  bool reaped = false;
  int status = 0;
  ~Child() {
    if (pid > 0 && !reaped) {
      kill(pid, SIGKILL);
      for (unsigned attempt = 0; attempt < 50; ++attempt) {
        const auto value = waitpid(pid, &status, WNOHANG);
        if (value == pid || (value < 0 && errno == ECHILD)) { reaped = true; break; }
        poll(nullptr, 0, 10);
      }
      // Never unwind into a correlated terminal unless cleanup is confirmed.
      // The outer supervisor still owns group cleanup when waitpid cannot
      // establish exit (for example an uninterruptible kernel wait).
      if (!reaped) _exit(70);
    }
  }
  void collect() {
    if (reaped) return;
    const auto result = waitpid(pid, &status, WNOHANG);
    if (result == pid) reaped = true;
    else if (result < 0 && errno != EINTR) fail("internal", "Lost the worker reap handle.", 70);
  }
};

std::vector<std::string> environment(const std::string& sdk, const std::string& native) {
  std::vector<std::string> values {"DART_SDK=" + sdk, "QFLI_DART_SDK=" + sdk,
      "LD_LIBRARY_PATH=" + native, "LANG=C.UTF-8", "LC_ALL=C.UTF-8"};
  for (const char* key : {"HOME", "TMPDIR", "PATH", "ANDROID_ROOT", "ANDROID_DATA",
                         "ANDROID_ART_ROOT", "ANDROID_I18N_ROOT", "ANDROID_TZDATA_ROOT"}) {
    const char* value = std::getenv(key);
    if (value && std::strlen(value) <= kPathBytes) values.push_back(std::string(key) + "=" + value);
  }
  return values;
}
struct WorkerResult { std::string bytes; int exitCode; };
WorkerResult runWorker(const std::string& runtime, const std::string& worker,
                       const std::string& sdk, const std::string& native,
                       const std::string& output, const std::string& action,
                       const std::string& source, Clock::time_point deadline) {
  Pipe input, standard, diagnostic;
  std::vector<std::string> arguments {runtime, "--disable-dart-dev", worker,
                                     "--action", action, "--output-dir", output};
  auto env = environment(sdk, native);
  std::vector<char*> argv, envp;
  for (auto& arg : arguments) argv.push_back(arg.data());
  for (auto& item : env) envp.push_back(item.data());
  argv.push_back(nullptr); envp.push_back(nullptr);
  if (interrupted) fail("cancelled", "JSON operation cancelled.", 130);
  if (Clock::now() >= deadline) fail("timeout", "JSON operation timed out.", 124);
  const pid_t parent = getpid();
  Child child;
  child.pid = fork();
  if (child.pid < 0) fail("internal", "Cannot launch the installed VM.", 70);
  if (!child.pid) {
    // Remain in the parent's supervised group: no setsid/setpgid/daemon.
    if (prctl(PR_SET_PDEATHSIG, SIGKILL) != 0 || getppid() != parent) _exit(70);
    signal(SIGTERM, SIG_DFL); signal(SIGINT, SIG_DFL); signal(SIGPIPE, SIG_DFL);
    umask(0077);  // Child only; worker's exclusive output must be exactly 0600.
    if (dup2(input.readEnd.get(), STDIN_FILENO) < 0 ||
        dup2(standard.writeEnd.get(), STDOUT_FILENO) < 0 ||
        dup2(diagnostic.writeEnd.get(), STDERR_FILENO) < 0) _exit(70);
    execve(runtime.c_str(), argv.data(), envp.data());
    _exit(70);
  }
  input.readEnd.reset(); standard.writeEnd.reset(); diagnostic.writeEnd.reset();
  nonblocking(input.writeEnd.get()); nonblocking(standard.readEnd.get()); nonblocking(diagnostic.readEnd.get());
  std::string response;
  std::size_t sent = 0, stderrBytes = 0;
  bool stopping = false, killed = false;
  Clock::time_point stopAt;
  std::string stopCode, stopText;
  int stopStatus = 70;
  auto stop = [&](const char* code, const char* text, int status) {
    if (stopping) return;
    stopping = true; stopCode = code; stopText = text; stopStatus = status; stopAt = Clock::now();
    input.writeEnd.reset();
    if (!child.reaped) kill(child.pid, SIGTERM);
  };
  for (;;) {
    child.collect();
    const auto now = Clock::now();
    if (interrupted) stop("cancelled", "JSON operation cancelled.", 130);
    if (now >= deadline) stop("timeout", "JSON operation timed out.", 124);
    if (stopping && !child.reaped && now - stopAt >= std::chrono::seconds(2) && !killed) {
      kill(child.pid, SIGKILL); killed = true;
    }
    // Descendants retaining a pipe prevent a clean terminal. The outer
    // supervisor owns group cleanup and reports stop_unconfirmed in that case.
    if (stopping && now - stopAt >= std::chrono::seconds(3) &&
        (!child.reaped || standard.readEnd.get() >= 0 || diagnostic.readEnd.get() >= 0))
      throw CleanupUnconfirmed();
    if (input.writeEnd.get() >= 0 && sent == source.size()) input.writeEnd.reset();
    if (child.reaped && standard.readEnd.get() < 0 && diagnostic.readEnd.get() < 0) break;
    std::array<pollfd, 3> polls {{{input.writeEnd.get(), POLLOUT, 0},
        {standard.readEnd.get(), POLLIN, 0}, {diagnostic.readEnd.get(), POLLIN, 0}}};
    const int ready = poll(polls.data(), polls.size(), 20);
    if (ready < 0 && errno == EINTR) continue;
    if (ready < 0) { stop("internal", "Worker pipe polling failed.", 70); continue; }
    if (input.writeEnd.get() >= 0 && polls[0].revents) {
      const auto count = write(input.writeEnd.get(), source.data() + sent, source.size() - sent);
      if (count > 0) sent += static_cast<std::size_t>(count);
      else if (count < 0 && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) input.writeEnd.reset();
    }
    for (std::size_t i = 1; i <= 2; ++i) {
      Fd& stream = i == 1 ? standard.readEnd : diagnostic.readEnd;
      if (stream.get() < 0 || !polls[i].revents) continue;
      // Bound each drain turn so an infinite writer cannot starve the deadline.
      for (unsigned turn = 0; turn < 4; ++turn) {
        std::array<char, 8192> buffer {};
        const auto count = read(stream.get(), buffer.data(), buffer.size());
        if (!count) { stream.reset(); break; }
        if (count < 0 && errno == EINTR) continue;
        if (count < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) break;
        if (count < 0) { stream.reset(); stop("internal", "Worker pipe read failed.", 70); break; }
        const auto size = static_cast<std::size_t>(count);
        if (i == 1) {
          if (size <= kEnvelopeBytes - response.size() && !stopping) response.append(buffer.data(), size);
          else stop("output_limit", "Worker metadata exceeds its byte limit.", 4);
        } else {
          // VM stderr is private diagnostic noise, not semantic JSON and never
          // copied into public stdout or unbounded logs. Always drain it.
          if (stderrBytes <= 131072) stderrBytes += size;
          if (stderrBytes > 131072) stop("output_limit", "Worker diagnostics exceed their byte limit.", 4);
        }
      }
    }
  }
  if (stopping) throw Failure(stopCode, stopText.c_str(), stopStatus);
  if (!WIFEXITED(child.status) || sent != source.size())
    fail("internal", "Worker did not finish its complete input.", 70);
  return {std::move(response), WEXITSTATUS(child.status)};
}

Json verifyMetadata(const WorkerResult& result) {
  Json value;
  try { value = parse(result.bytes); }
  catch (...) { fail("protocol_error", "Worker returned malformed metadata.", 70); }
  if (!keys(value, {"valid", "failure", "message", "problems"}) ||
      !(value["valid"].is_null() || value["valid"].is_boolean()) ||
      !(value["message"].is_null() || value["message"].is_string()) || !value["problems"].is_array())
    fail("protocol_error", "Worker metadata schema mismatch.", 70);
  const std::array<const char*, 5> failure {nullptr, "invalidJson", "invalidUtf8", "inputTooLarge", "outputTooLarge"};
  const int code = result.exitCode;
  if (code != 70 && (code < 0 || code > 4)) fail("protocol_error", "Unknown private worker status.", 70);
  const Json expectedFailure = code == 70 ? Json("internal") :
      (failure[static_cast<std::size_t>(code)] ? Json(failure[static_cast<std::size_t>(code)]) : Json(nullptr));
  const Json expectedValid = (code == 0 || code == 4) ? Json(true) : (code == 1 ? Json(false) : Json(nullptr));
  if (value["failure"] != expectedFailure || value["valid"] != expectedValid ||
      (code == 0 ? !value["message"].is_null() : !value["message"].is_string()) ||
      (code == 1 ? value["problems"].empty() : !value["problems"].empty()))
    fail("protocol_error", "Worker status contradicts its metadata.", 70);
  for (const auto& problem : value["problems"]) {
    if (!keys(problem, {"message", "startOffset", "endOffset", "line", "column"}) || !problem["message"].is_string())
      fail("protocol_error", "Worker diagnostic schema mismatch.", 70);
    const auto start = integer(problem["startOffset"], kSourceBytes, "protocol_error", 70);
    const auto end = integer(problem["endOffset"], kSourceBytes, "protocol_error", 70);
    if (end < start || end - start > 1 || integer(problem["line"], kSourceBytes + 1, "protocol_error", 70) == 0 ||
        integer(problem["column"], kSourceBytes + 1, "protocol_error", 70) == 0)
      fail("protocol_error", "Worker diagnostic range mismatch.", 70);
  }
  return value;
}

void pending(Clock::time_point deadline) {
  if (interrupted) fail("cancelled", "JSON operation cancelled.", 130);
  if (Clock::now() >= deadline) fail("timeout", "JSON operation timed out.", 124);
}
struct WorkerOutput {
  std::string path, name;
  Fd root, privateRoot;
  WorkerOutput(const std::string& output, int outputRoot)
      : path(output), name(randomName()), root(duplicate(outputRoot)) {
    if (mkdirat(root.get(), name.c_str(), 0700) != 0)
      fail("internal", "Cannot create private worker output.", 70);
    privateRoot.reset(openat(root.get(), name.c_str(), O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW));
    ownedDirectory(privateRoot.get(), true);
  }
  Fd reopen() const {
    auto reopenedRoot = directory(path);
    ownedDirectory(reopenedRoot.get(), true);
    if (!same(info(root.get()), info(reopenedRoot.get())))
      fail("payload_integrity", "Session output root changed.", 70);
    Fd reopened(openat(reopenedRoot.get(), name.c_str(), O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW));
    ownedDirectory(reopened.get(), true);
    if (!same(info(privateRoot.get()), info(reopened.get())))
      fail("payload_integrity", "Worker output directory changed.", 70);
    return reopened;
  }
  Fd diagnostics(const std::string& bytes, Clock::time_point deadline) const {
    // The complete response has passed verifyMetadata before any bytes reach
    // disk. Never overwrite a worker-supplied entry or follow a link.
    if (bytes.empty() || bytes.size() > kEnvelopeBytes)
      fail("protocol_error", "Invalid semantic artifact size.", 70);
    pending(deadline);
    auto reopened = reopen();
    Fd file(openat(reopened.get(), "json-diagnostics.json",
                   O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600));
    if (file.get() < 0 || fchmod(file.get(), 0600) != 0)
      fail("internal", "Cannot reserve a private diagnostics artifact.", 70);
    ownedFile(file.get(), true);
    for (std::size_t offset = 0; offset < bytes.size();) {
      pending(deadline);
      const auto count = write(file.get(), bytes.data() + offset, bytes.size() - offset);
      if (count < 0 && errno == EINTR) continue;
      if (count <= 0) fail("internal", "Cannot write the complete diagnostics artifact.", 70);
      offset += static_cast<std::size_t>(count);
    }
    int flushed;
    do { flushed = fsync(file.get()); } while (flushed != 0 && errno == EINTR && !interrupted);
    pending(deadline);
    if (flushed != 0) fail("internal", "Cannot flush the diagnostics artifact.", 70);
    ownedFile(file.get(), true);
    return file;
  }
};
struct Artifacts {
  struct Item {
    Json descriptor;
    std::string fileName, digest;
    Fd file;
    struct stat observed;
    std::size_t size;
  };
  const WorkerOutput& output;
  std::size_t bytes = 0;
  std::vector<Item> items;
  void add(const char* fileName, const char* id, const char* type, std::size_t maximum,
           const std::string* expected = nullptr, int reserved = -1) {
    auto reopened = output.reopen();
    auto file = relativeFile(reopened.get(), fileName);
    ownedFile(file.get(), true);
    if (reserved >= 0 && !unchanged(info(reserved), info(file.get())))
      fail("payload_integrity", "Reserved diagnostics artifact changed.", 70);
    const auto contents = readFile(file.get(), std::min(maximum, kArtifactBytes - bytes), "output_limit", 4);
    ownedFile(file.get(), true);
    if (contents.empty() || !utf8(contents) || (expected && contents != *expected))
      fail("payload_integrity", "Artifact differs from its complete validated bytes.", 70);
    const auto digest = picosha2::hash256_hex_string(contents);
    Json descriptor {{"id", id}, {"path", output.name + "/" + fileName}, {"type", type},
                     {"size", contents.size()}, {"sha256", digest}, {"abi", "none"}, {"runMode", "none"}};
    const auto observed = info(file.get());
    bytes += contents.size();
    items.push_back({std::move(descriptor), fileName, digest, std::move(file), observed, contents.size()});
  }
  void publish(Events& events, Clock::time_point deadline) const {
    // Retain the original descriptors, then reopen and rehash every named
    // regular file before emitting any descriptor. Renames/replacements do not
    // turn an earlier successful read into permission to deliver other bytes.
    auto reopened = output.reopen();
    for (const auto& item : items) {
      pending(deadline);
      ownedFile(item.file.get(), true);
      auto current = relativeFile(reopened.get(), item.fileName);
      ownedFile(current.get(), true);
      const auto contents = readFile(current.get(), item.size, "payload_integrity", 70);
      if (!unchanged(item.observed, info(item.file.get())) || !unchanged(item.observed, info(current.get())) ||
          contents.size() != item.size || picosha2::hash256_hex_string(contents) != item.digest)
        fail("payload_integrity", "Artifact changed before publication.", 70);
    }
    reopened = output.reopen();
    if (!directoryContainsOnly(reopened.get(), "json-diagnostics.json",
                               items.size() == 2 ? "formatted-document.json" : nullptr))
      fail("payload_integrity", "Artifact inventory changed before publication.", 70);
    pending(deadline);
    for (const auto& item : items) {
      auto current = relativeFile(reopened.get(), item.fileName);
      ownedFile(current.get(), true);
      if (!unchanged(item.observed, info(item.file.get())) || !unchanged(item.observed, info(current.get())))
        fail("payload_integrity", "Artifact changed at publication.", 70);
      pending(deadline);
      events.emit("artifact", {{"artifact", item.descriptor}});
    }
  }
};
int deliverMetadata(const WorkerResult& result, const std::string& action, const WorkerOutput& output,
                    Events& events, Clock::time_point deadline) {
  (void)verifyMetadata(result);
  pending(deadline);
  const bool formatted = action == "format" && result.exitCode == 0;
  if (!directoryContainsOnly(output.privateRoot.get(), formatted ? "formatted-document.json" : nullptr))
    fail("protocol_error", "Worker produced an unexpected artifact.", 70);
  // Private child stdout is semantic JSON, not program text. Publish its exact
  // validated bytes only as a declared diagnostics artifact, including errors.
  auto diagnostics = output.diagnostics(result.bytes, deadline);
  Artifacts artifacts {output, 0, {}};
  artifacts.add("json-diagnostics.json", "json-diagnostics", "diagnostics", kEnvelopeBytes, &result.bytes, diagnostics.get());
  if (formatted)
    artifacts.add("formatted-document.json", "formatted-document", "formatted-document", kArtifactBytes);
  if (!directoryContainsOnly(output.privateRoot.get(), "json-diagnostics.json",
                             formatted ? "formatted-document.json" : nullptr))
    fail("payload_integrity", "Artifact inventory changed before publication.", 70);
  artifacts.publish(events, deadline);
  pending(deadline);
  switch (result.exitCode) {
    case 0: case 1:
      events.emit("done", {{"exitCode", result.exitCode}, {"outputTruncated", false}}); return result.exitCode;
    case 2: return events.error(Failure("bad_request", "JSON source is not valid UTF-8.", 2));
    case 3: return events.error(Failure("payload_too_large", "JSON source exceeds its byte limit.", 3));
    case 4: return events.error(Failure("output_limit", "Formatted document exceeds the product limit.", 4));
    default: return events.error(Failure("internal", "JSON worker failed.", 70));
  }
}
void noStdin(Clock::time_point deadline) {
  // Profile stdinPolicy=none. Do not infer stdinPresent from pipe length.
  nonblocking(STDIN_FILENO);
  for (;;) {
    if (interrupted) fail("cancelled", "JSON operation cancelled.", 130);
    if (Clock::now() >= deadline) fail("timeout", "Input EOF deadline expired.", 124);
    char byte;
    const auto count = read(STDIN_FILENO, &byte, 1);
    if (!count) return;
    if (count > 0) fail("bad_request", "JSON actions do not accept program stdin.");
    if (errno == EINTR) continue;
    if (errno != EAGAIN && errno != EWOULDBLOCK) fail("bad_request", "Cannot establish finite stdin.");
    pollfd pipe {STDIN_FILENO, POLLIN, 0};
    poll(&pipe, 1, 20);
  }
}

int execute(const Json& request, Events& events, Clock::time_point start) {
  if (!keys(request, {"protocol", "sessionId", "action", "language", "projectRoot", "entry",
                      "outputDir", "assetsRoot", "timeoutMs", "stdinPresent", "argv", "lease"}, {"options"}))
    fail("bad_request", "A required action field is missing.");
  if (!request["action"].is_string()) fail("bad_request", "Action must be a string.");
  const auto action = request["action"].get<std::string>();
  if (action != "validate" && action != "format") fail("unsupported_action", "JSON supports validate and format only.");
  if (request["language"] != "json") fail("unsupported_language", "JSON driver requires language json.");
  const auto timeout = integer(request["timeoutMs"], 120000);
  if (timeout < 1000) fail("bad_request", "Timeout is outside the supported budget.");
  const auto deadline = start + std::chrono::milliseconds(timeout);
  events.writeDeadline = deadline + std::chrono::seconds(5);
  if (!request["stdinPresent"].is_boolean() || request["stdinPresent"] != false ||
      !request["argv"].is_array() || !request["argv"].empty() ||
      (request.contains("options") && (!request["options"].is_object() || !request["options"].empty())))
    fail("bad_request", "JSON requires empty argv/options and stdinPresent false.");
  // Request paths keep canonical spelling; directory handles additionally
  // establish identity without following any intermediate symbolic link.
  const auto project = pathField(request, "projectRoot");
  const auto entry = pathField(request, "entry", false, kRelativePathBytes);
  const auto output = pathField(request, "outputDir");
  const auto assets = pathField(request, "assetsRoot");
  auto root = directory(project); ownedDirectory(root.get(), false);
  Fd cwd(open(".", O_PATH | O_DIRECTORY | O_CLOEXEC));
  if (cwd.get() < 0 || !same(info(cwd.get()), info(root.get())))
    fail("bad_request", "Cwd does not match the project root.");
  auto outputRoot = directory(output); ownedDirectory(outputRoot.get(), true);
  auto assetRoot = directory(assets); ownedDirectory(assetRoot.get(), false);
  if (withinDirectory(outputRoot.get(), root.get()) || withinDirectory(outputRoot.get(), assetRoot.get()))
    fail("bad_request", "Output must be separate from source and runtime assets.");
  if (!emptyDirectory(outputRoot.get())) fail("bad_request", "Session output directory is not fresh.");
  auto input = relativeFile(root.get(), entry);
  noStdin(deadline);
  std::string source;
  try { source = readFile(input.get(), kSourceBytes); }
  catch (const Failure& error) {
    if (error.code != "payload_too_large") throw;
    // Refuse before launching a VM, but preserve the frozen worker's exact
    // bounded semantic response so product/extension diagnostics remain equal.
    pending(deadline);
    WorkerOutput privateOutput(output, outputRoot.get());
    const WorkerResult result {
        "{\"valid\":null,\"failure\":\"inputTooLarge\",\"message\":\"Input exceeds the 2 MiB UTF-8 byte limit.\",\"problems\":[]}", 3};
    return deliverMetadata(result, action, privateOutput, events, deadline);
  }
  // The compiled ABI already matched the lease ABI during preaccept validation.
  const auto executable = ownExecutable();
  const auto native = executable.substr(0, executable.find_last_of('/'));
  auto nativeRoot = directory(native);
  const auto nativeStat = info(nativeRoot.get());
  if (!S_ISDIR(nativeStat.st_mode) || (nativeStat.st_mode & 0022) != 0 ||
      (nativeStat.st_uid != 0 && nativeStat.st_uid != 1000 && nativeStat.st_uid != geteuid()))
    fail("toolchain_unavailable", "Installed native directory is unsafe.", 70);
  const auto runtime = native + "/libqfli_dartvm.so";
  Fd vm(openat(nativeRoot.get(), "libqfli_dartvm.so", O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW));
  if (vm.get() < 0) fail("toolchain_unavailable", "Installed VM is unavailable.", 70);
  const auto vmStat = info(vm.get());
  if (!S_ISREG(vmStat.st_mode) || vmStat.st_uid != nativeStat.st_uid ||
      !(vmStat.st_mode & 0111) || (vmStat.st_mode & 06022) != 0 || vmStat.st_nlink != 1)
    fail("toolchain_unavailable", "Installed VM is not a safe executable.", 70);
  const auto worker = assets + "/worker/toolchain/json_worker.dart";
  auto workerFile = relativeFile(assetRoot.get(), "worker/toolchain/json_worker.dart");
  // Preserve the fixed ../lib/json imports; both files belong to the lease.
  auto adapterFile = relativeFile(assetRoot.get(), "worker/lib/json/json_toolchain_adapter.dart");
  auto workbenchFile = relativeFile(assetRoot.get(), "worker/lib/json/json_workbench.dart");
  // Runtime data path is fixed by the generated selected-ABI layout, never an
  // environment/request override. Preparation owns inventory/link validation.
  const auto sdk = assets + "/dart-sdk";
  auto sdkRoot = directory(sdk); ownedDirectory(sdkRoot.get(), false);
  pending(deadline);
  WorkerOutput privateOutput(output, outputRoot.get());
  const auto result = runWorker(runtime, worker, sdk, native, output + "/" + privateOutput.name, action, source, deadline);
  return deliverMetadata(result, action, privateOutput, events, deadline);
}

Json trustedRequest(int argc, char** argv) {
  if (argc != 3 || std::strcmp(argv[1], "--qfli-request") != 0) throw std::runtime_error("arguments");
  const std::string path = argv[2];
  if (!pathValid(path, true, kPathBytes) || path == "/") throw std::runtime_error("request path");
  const auto slash = path.find_last_of('/');
  auto parent = directory(slash == 0 ? "/" : path.substr(0, slash));
  ownedDirectory(parent.get(), true);
  Fd file(openat(parent.get(), path.substr(slash + 1).c_str(), O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW));
  ownedFile(file.get(), true);
  auto request = parse(readFile(file.get(), kEnvelopeBytes));
  // Closed envelope membership is preaccept trust. Field values other than
  // protocol/session/lease are semantic checks performed after accepted. The
  // lease includes the compiled-ABI equality, so a foreign ABI rejects here.
  // Amendment 2 closes the lease version string; amendment 5 closes the full
  // decoded package name. No independent installed identity is available here.
  // Amendment 4 closes declared artifact bytes even when an unadmitted build
  // never runs the action, so every compiled artifact stays inside the budget.
  if (!keys(request, {"protocol", "sessionId", "lease"},
            {"action", "language", "projectRoot", "entry", "outputDir", "assetsRoot", "timeoutMs",
             "stdinPresent", "argv", "options"}) ||
      request["protocol"] != kProtocol || !hex(request["sessionId"], 32) || !leaseValid(request["lease"]))
    throw std::runtime_error("uncorrelated envelope");
  return request;
}
}  // namespace

int main(int argc, char** argv) {
  const auto start = Clock::now();
  struct sigaction handler {};
  handler.sa_handler = onSignal;
  sigemptyset(&handler.sa_mask);
  sigaction(SIGTERM, &handler, nullptr); sigaction(SIGINT, &handler, nullptr);
  signal(SIGPIPE, SIG_IGN);
  Json request;
  try { request = trustedRequest(argc, argv); }
  catch (...) {
    // One fixed diagnostic, no untrusted interpolation and no stdout/events.
    const auto ignored = write(STDERR_FILENO, kReject, sizeof(kReject) - 1);
    (void)ignored;
    return 2;
  }
  Events events {request["sessionId"].get<std::string>(), start + std::chrono::seconds(125)};
  try {
    nonblocking(STDOUT_FILENO);
    events.emit("accepted", {{"lease", request["lease"]}});
    return execute(request, events, start);
  } catch (const Failure& error) {
    // Parent SIGTERM is an explicit request, not a successful interrupted read.
    try { return events.error(error); } catch (...) { return 70; }
  } catch (const CleanupUnconfirmed&) {
    // An unconfirmed child/pipe cleanup must not claim a terminal. The host's
    // native supervisor retains its group/lease and reports stop_unconfirmed.
    return 70;
  } catch (...) {
    try { return events.error(Failure("internal", "JSON driver failed.", 70)); }
    catch (...) { return 70; }
  }
}
