/** 首次引导的三项以服务里的实际状态为准，收起记录只控制清单显示。 */
export function onboardingState(apiKeySet: boolean, projects: number, tasks: number, dismissed: boolean) {
  const done = { model: apiKeySet, project: projects > 0, task: tasks > 0 }
  const complete = done.model && done.project && done.task
  return { done, complete, show: !dismissed && !complete }
}
