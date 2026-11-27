from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Any, Iterable
from base_utils.logger_base import setting_logger

logger = setting_logger("thread_base")

def thread_pool_executor(
        target_func: Callable,
        dataset: Iterable[Any],
        max_workers: int = 100,
        return_results: bool = True,
        raise_on_error: bool = False,
        **kwargs
) -> list:
    """
    通用线程池执行器

    Args:
        target_func: 需要多线程执行的目标函数
        dataset: 数据集，每个元素会作为 target_func 的第一个位置参数传入
        max_workers: 最大线程数，默认50
        return_results: 是否收集并返回所有执行结果，默认True
        raise_on_error: 遇到异常时是否抛出，默认False（异常会被捕获并记录）
        **kwargs: 额外关键字参数，会传递给 target_func

    Returns:
        如果 return_results=True，返回 [(index, result, message)] 列表，**已按 dataset 中的
        原始下标 index 升序排列**（线程池完成顺序与 dataset 顺序无关，故返回值做了排序，
        调用方可直接按下标对应回原数据）。
        如果 return_results=False，返回空列表

        注意：index 是该条数据在 dataset 中的位置，可用于定位"哪一条任务"成功/失败。
        异常任务不会中断执行，会以 (index, False, Exception 对象) 的形式出现，
        此时第三项是异常对象而非 message 字符串，拼接文本前需自行 str() 转换。

    Example:
        # 基础用法
        results = thread_pool_executor(
            target_func=send_single_request,
            dataset=range(100),
            max_workers=20,
            client=http_client,
            json_data=payload
        )

        # 自定义函数 + 数据集
        def process_item(item, multiplier=1):
            return item * multiplier

        results = thread_pool_executor(
            target_func=process_item,
            dataset=[1, 2, 3, 4, 5],
            max_workers=3,
            multiplier=10
        )
    """
    results = []

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        # 提交所有任务，index 用于追踪原始顺序
        futures = {
            executor.submit(target_func, item, **kwargs): idx
            for idx, item in enumerate(dataset)
        }

        # 等待所有任务完成
        for future in as_completed(futures):
            idx = futures[future]
            try:
                result,message = future.result()
                if return_results:
                    results.append((idx, result, message))
                logger.debug(f"Task {idx} completed successfully")
            except Exception as e:
                error_msg = f"Task {idx} failed: {type(e).__name__}: {e}"
                logger.error(error_msg)
                if return_results:
                    results.append((idx, False, e))
                if raise_on_error:
                    raise

    # 按原始顺序排序（process_results 返回的是排序后的副本，必须接住）
    # 错误日志已在上面 future 循环里逐条打过，这里传 log_errors=False 避免重复输出。
    if results:
        results = process_results(results=results, log_errors=False, sort_by_index=0)
    return results


def thread_pool_executor_with_progress(
        target_func: Callable,
        dataset: Iterable[Any],
        max_workers: int = 100,
        return_results: bool = True,
        raise_on_error: bool = False,
        **kwargs
) -> list:
    """
    带进度打印的线程池执行器（适用于长任务）

    Args:
        target_func: 需要多线程执行的目标函数
        dataset: 数据集，每个元素会作为 target_func 的第一个位置参数传入
        max_workers: 最大线程数，默认50
        return_results: 是否收集并返回所有执行结果，默认True
        raise_on_error: 遇到异常时是否抛出，默认False
        **kwargs: 额外关键字参数，会传递给 target_func

    Returns:
        如果 return_results=True，返回 [(index, result, message)] 列表，**已按 dataset 中的
        原始下标 index 升序排列**（线程池完成顺序与 dataset 顺序无关，故返回值做了排序）。
        异常任务会以 (index, False, Exception 对象) 的形式出现。
    """
    results = []
    dataset = list(dataset)  # 确保可迭代对象能被多次遍历
    total = len(dataset)
    completed = 0

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(target_func, item, **kwargs): idx
            for idx, item in enumerate(dataset)
        }

        for future in as_completed(futures):
            idx = futures[future]
            completed += 1
            try:
                result,message = future.result()
                if return_results:
                    results.append((idx, result, message))
            except Exception as e:
                error_msg = f"Task {idx} failed: {type(e).__name__}: {e}"
                logger.error(error_msg)
                if return_results:
                    results.append((idx, False, e))
                if raise_on_error:
                    raise

            if completed % 10 == 0 or completed == total:
                print(f"Progress: {completed}/{total} ({completed / total * 100:.1f}%)")

    # 错误日志已在上面 future 循环里逐条打过，这里传 log_errors=False 避免重复输出。
    if results:
        results = process_results(results=results, log_errors=False, sort_by_index=0)
    return results


def process_results(results, log_errors=True, sort_by_index=0):
    """
    处理结果列表，可选排序和错误日志

    Args:
        results: [(key, success, error_msg), ...] 格式的结果列表
        log_errors: 是否记录错误日志
        sort_by_index: 排序依据的字段索引，None表示不排序
    """
    # 避免原地修改，创建副本
    processed = results.copy()

    if sort_by_index is not None:
        processed.sort(key=lambda x: x[sort_by_index])

    if log_errors:
        for task_id, success, error in processed:
            # 明确解构，假设结构为 (task_id, success, error)
            if not success:
                logger.error(f"任务：【{task_id}】，执行状态【{success}】，错误原因：{error}")
    return processed