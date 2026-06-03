from __future__ import annotations

import json
import queue
import socket
import time
from pathlib import Path
from typing import Protocol

from decnef.realtime.volume import RealtimeVolumeResult


class FeedbackPublisher(Protocol):
    def publish(self, result: RealtimeVolumeResult) -> None:
        ...


def feedback_payload(result: RealtimeVolumeResult) -> dict[str, object]:
    payload: dict[str, object] = {
        "volume_idx": result.volume_idx,
        "timestamp": time.time(),
        "raw_nii": str(result.raw_nii),
        "mc_nii": str(result.mc_nii),
        "unwarped_nii": str(result.unwarped_nii),
        "reg_nii": str(result.reg_nii),
        "score_input_nii": str(result.score_input_nii),
        "reg_ready": bool(result.reg_ready),
        "fd_censor": int(result.fd_censor),
        "dvars_censor": int(result.dvars_censor),
    }
    if result.event_type is not None:
        payload["event_type"] = result.event_type
    if result.score_input_orig_nii is not None:
        payload["score_input_orig_nii"] = str(result.score_input_orig_nii)
    if result.fd is not None:
        payload["fd"] = float(result.fd)
    if result.score_raw is not None:
        payload["score_raw"] = float(result.score_raw)
    if result.score_z is not None:
        payload["score_z"] = float(result.score_z)
    return payload


class QueueFeedbackPublisher:
    def __init__(self, target_queue) -> None:
        self.target_queue = target_queue

    def publish(self, result: RealtimeVolumeResult) -> None:
        try:
            self.target_queue.put_nowait(feedback_payload(result))
        except AttributeError:
            self.target_queue.put(feedback_payload(result))
        except queue.Full:
            return


class UdpFeedbackPublisher:
    def __init__(self, host: str, port: int, socket_factory=socket.socket) -> None:
        self.host = str(host)
        self.port = int(port)
        self.socket = socket_factory(socket.AF_INET, socket.SOCK_DGRAM)

    def publish(self, result: RealtimeVolumeResult) -> None:
        payload = json.dumps(feedback_payload(result), sort_keys=True).encode("utf-8")
        self.socket.sendto(payload, (self.host, self.port))

    def close(self) -> None:
        self.socket.close()


class JsonlFeedbackPublisher:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def publish(self, result: RealtimeVolumeResult) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(feedback_payload(result), sort_keys=True) + "\n")


class LatestJsonFeedbackPublisher:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def publish(self, result: RealtimeVolumeResult) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(feedback_payload(result), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )


class CompositeFeedbackPublisher:
    def __init__(self, publishers: list[FeedbackPublisher]) -> None:
        self.publishers = list(publishers)

    def publish(self, result: RealtimeVolumeResult) -> None:
        for publisher in self.publishers:
            publisher.publish(result)
