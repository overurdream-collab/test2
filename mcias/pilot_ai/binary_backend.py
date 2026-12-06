"""Offline, experimental llama.cpp transport. The advisory protocol is the only result."""
from dataclasses import dataclass
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
import subprocess

from .protocol import AdvisoryProtocolError, AdvisoryResult, build_prompt, build_schema, parse_advisory

_SHA = re.compile(r"[0-9a-f]{64}\Z")


@dataclass(frozen=True, slots=True)
class BinaryAdvisoryConfig:
    executable: Path
    weights: Path
    executable_sha256: str
    weights_sha256: str
    family: str
    enabled: bool = False
    timeout_seconds: int = 75

    def __post_init__(self):
        if (not all(isinstance(p, Path) and p.is_absolute() for p in (self.executable, self.weights))
                or not all(isinstance(d, str) and _SHA.fullmatch(d)
                           for d in (self.executable_sha256, self.weights_sha256))
                or self.family not in ("qwen", "gemma", "ministral") or type(self.enabled) is not bool
                or type(self.timeout_seconds) is not int or not 1 <= self.timeout_seconds <= 180):
            raise ValueError("invalid offline advisory configuration")


def _stamp(path, expected=None):
    if path.is_symlink() or not path.is_file():
        raise ValueError("advisory asset must be a regular file")
    stats = path.stat()
    identity = (stats.st_dev, stats.st_ino, stats.st_size, stats.st_mtime_ns, stats.st_ctime_ns)
    if expected is not None:
        with path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError("offline advisory asset fingerprint mismatch")
        if _stamp(path) != identity:
            raise ValueError("offline advisory asset changed during verification")
    return identity


def _frame(text, family):
    # Reject special-token injection by encoding angle brackets in packet text.
    text = text.replace("<", r"\u003c").replace(">", r"\u003e")
    if family == "qwen":
        return "<|im_start|>user\n" + text + "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
    if family == "ministral":
        return "[INST]" + text + "[/INST]"
    return "<start_of_turn>user\n" + text + "\n<end_of_turn>\n<start_of_turn>model\n"


class BinaryAdvisoryClient:
    """Accept administrator-provisioned assets, never a document-supplied command.

    Pin all distribution files at deployment, including neighboring runtime
    libraries. This in-process check only binds our executable and GGUF. A
    deployment must keep that tree operator-writable only and enforce network
    isolation outside this client. There is no remote fallback.
    """
    def __init__(self, config):
        if type(config) is not BinaryAdvisoryConfig:
            raise ValueError("invalid offline advisory configuration")
        self.config = config
        self._assets = None
        if config.enabled:
            self._assets = (_stamp(config.executable, config.executable_sha256),
                            _stamp(config.weights, config.weights_sha256))

    def advise(self, packet):
        if not self.config.enabled:
            return AdvisoryResult("disabled")
        try:
            instruction, data = build_prompt(packet)
        except AdvisoryProtocolError:
            return AdvisoryResult("invalid_review_packet")
        packet_digest = sha256(data.encode("ascii")).hexdigest()
        if all(e.status == "pass" for e in packet.evidence):
            return AdvisoryResult("no_advisory_signal", packet_sha256=packet_digest)
        try:
            config = self.config
            if (_stamp(config.executable), _stamp(config.weights)) != self._assets:
                return AdvisoryResult("local_assets_changed", packet_sha256=packet_digest)
            child = subprocess.run([
                str(config.executable), "-m", str(config.weights), "-ngl", "0", "-t", "4",
                "-c", "3072", "-n", "256", "-no-cnv", "--no-display-prompt",
                "--temp", "0", "--seed", "2026", "--no-warmup",
                "--json-schema", json.dumps(build_schema(packet), ensure_ascii=True),
                "-p", _frame(instruction + "\n" + data, config.family),
            ], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                timeout=config.timeout_seconds, env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
            if child.returncode or len(child.stdout) > 4096:
                return AdvisoryResult("local_response_rejected", packet_sha256=packet_digest)
            output = child.stdout.decode("ascii").strip()
            if output.endswith("[end of text]"):
                output = output.removesuffix("[end of text]").rstrip()
            return parse_advisory(packet, output)
        except (OSError, subprocess.SubprocessError):
            return AdvisoryResult("local_service_unavailable", packet_sha256=packet_digest)
        except (ValueError, RecursionError):
            return AdvisoryResult("local_response_rejected", packet_sha256=packet_digest)
