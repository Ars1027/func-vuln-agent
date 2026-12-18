import { useState } from "react";

import type { TaskState } from "../state/store";

/** 仅记录用户主动选择。任务首次加载时直接显示快照中的首个样本。 */
export function useSelectedSample(state: TaskState) {
  const [selection, setSelection] = useState<{ taskId: string | null; key: string } | null>(null);
  const selectedKey =
    selection?.taskId === state.taskId && state.samples[selection.key]
      ? selection.key
      : state.order[0] ?? null;

  return {
    selectedKey,
    setSelectedKey: (key: string) => setSelection({ taskId: state.taskId, key }),
  };
}
