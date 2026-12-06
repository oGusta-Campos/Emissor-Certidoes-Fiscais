(() => {
  async function once(operation, wait) {
    try {
      return await operation();
    } catch (_firstError) {
      await wait();
      return operation();
    }
  }

  globalThis.PreparationRetry = {once};
})();
