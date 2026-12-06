/* 拉速展示模型：结批机次只能展示结批快照，手改值绝不当作生效值。 */
(function (global) {
  function num(v, fallback) {
    const n = Number(v);
    return Number.isFinite(n) ? n : fallback;
  }

  function describeRun(run) {
    const locked = String(run.batch_status) === "closed" || !!run.speed_locked;
    const effective = num(
      run.effective_draw_speed_mm_min,
      num(run.draw_speed_mm_min, 0)
    );
    return {
      locked: locked,
      editable: !locked,
      effective: effective,
      version: num(run.speed_version, 1),
      display: effective + " mm/min",
      badge: locked ? "结批锁速" : "可调",
      note: locked ? "拉速已停在结批数字上，现场不再改速" : "",
    };
  }

  global.GlassSpeedDisplay = { describeRun: describeRun };
})(window);
