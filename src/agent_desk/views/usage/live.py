"""The usage view on the daemon: today's or this week's usage, from the data the host passes.

The view never reads anything itself: the daemon's provider reads the transcripts on a worker
thread and the host puts the last accepted read in `ViewState.usage`. Key 1 shows today and key 2
the week; key 3 and the knob press do nothing here, and the knob moves to the next view. It never
decides, defers or approves anything.
"""

from collections.abc import Hashable

from PIL.Image import Image

from agent_desk.core.inputs import GenericInput
from agent_desk.views.contract import Action, BaseLiveView, Bindings, Consumed, ViewState
from agent_desk.views.usage.model import Period, UsageModel
from agent_desk.views.usage.render import Notice, render_usage, usage_bindings

_PERIOD_KEYS: dict[GenericInput, Period] = {"key1": "today", "key2": "week"}


class UsageLiveView(BaseLiveView):
    def __init__(self) -> None:
        self._period: Period = "today"

    def _model(self, state: ViewState) -> tuple[UsageModel | None, Notice]:
        data = state.usage
        if data is None:
            return None, "loading"
        if data.status == "unavailable":
            return None, "unavailable"
        period = data.today if self._period == "today" else data.week
        if not period.projects and period.totals.sessions == 0:
            return None, "empty.today" if self._period == "today" else "empty.week"
        updated = data.read_at.astimezone().time().replace(second=0, microsecond=0)
        return UsageModel(self._period, period.projects, period.totals, updated), "loading"

    def render(self, size: tuple[int, int], state: ViewState) -> Image:
        model, notice = self._model(state)
        return render_usage(
            model,
            size,
            state.theme,
            state.loc,
            state.quota,
            notice=notice,
            period=self._period,
            resets=state.quota_resets,
            notch=state.notch,
        )

    def state_key(self, state: ViewState) -> Hashable:
        model, notice = self._model(state)
        return (self._period, notice, model, state.quota_resets)

    def bindings(self, state: ViewState) -> Bindings:
        return usage_bindings(self._period, state.loc)

    def on_input(self, input: GenericInput, state: ViewState) -> Action | None:
        period = _PERIOD_KEYS.get(input)
        if period is None:
            return None
        self._period = period
        return Consumed()

    def wants_focus(self, state: ViewState) -> bool:
        return False
