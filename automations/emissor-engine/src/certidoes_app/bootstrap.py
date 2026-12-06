from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from certidoes_app.diagnostics import DiagnosticLog, DiagnosticWriter
from certidoes_app.domain import EmissionRequest, EmissionResult
from certidoes_app.extension.bridge import LocalExtensionBridge
from certidoes_app.extension.coordinator import ExtensionEmissionCoordinator
from certidoes_app.files import FileManager
from certidoes_app.settings import AppSettings


UpdateCallback = Callable[[EmissionResult], None]


@dataclass(slots=True)
class ApplicationServices:
    settings: AppSettings
    bridge: LocalExtensionBridge
    diagnostics: DiagnosticWriter = field(default_factory=DiagnosticLog)

    def start(self) -> None:
        self.bridge.start()

    def close(self) -> None:
        self.bridge.close()

    def extension_connected(self) -> bool:
        return self.bridge.is_connected()

    def skip_current(self) -> bool:
        return self.bridge.skip_active()

    def repeat_current(self) -> bool:
        return self.bridge.repeat_active()

    def capture_current_error(self) -> bool:
        return self.bridge.request_error_capture()

    def reset_session(self) -> None:
        self.bridge.cancel_run()

    def begin_session(self) -> None:
        self.bridge.begin_run()

    async def run(
        self,
        request: EmissionRequest,
        on_update: UpdateCallback,
    ) -> Sequence[EmissionResult]:
        coordinator = ExtensionEmissionCoordinator(
            self.bridge,
            FileManager(
                self.settings.base_dir,
                create_order_folder=request.create_order_folder,
            ),
            diagnostics=self.diagnostics,
        )
        return await coordinator.run(request, on_update)

    async def retry(
        self,
        request: EmissionRequest,
        previous_results: Sequence[EmissionResult],
        on_update: UpdateCallback,
    ) -> Sequence[EmissionResult]:
        coordinator = ExtensionEmissionCoordinator(
            self.bridge,
            FileManager(
                self.settings.base_dir,
                create_order_folder=request.create_order_folder,
            ),
            diagnostics=self.diagnostics,
        )
        return await coordinator.retry_failed(request, previous_results, on_update)


def build_services(settings: AppSettings) -> ApplicationServices:
    return ApplicationServices(settings, LocalExtensionBridge())
