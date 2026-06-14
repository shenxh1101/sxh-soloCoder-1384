import uuid
import time
import threading
import os
import json
from datetime import datetime, timedelta


class Task:
    STATUS_PENDING = 'pending'
    STATUS_RUNNING = 'running'
    STATUS_COMPLETED = 'completed'
    STATUS_FAILED = 'failed'

    def __init__(self, task_type, params=None):
        self.id = str(uuid.uuid4())
        self.type = task_type
        self.status = self.STATUS_PENDING
        self.progress = 0
        self.message = '等待处理...'
        self.params = params or {}
        self.result = None
        self.error = None
        self.created_at = datetime.now()
        self.updated_at = datetime.now()
        self.files = []

    def update(self, progress=None, message=None, status=None, result=None, error=None):
        if progress is not None:
            self.progress = progress
        if message is not None:
            self.message = message
        if status is not None:
            self.status = status
        if result is not None:
            self.result = result
        if error is not None:
            self.error = error
        self.updated_at = datetime.now()

    def to_dict(self):
        return {
            'id': self.id,
            'type': self.type,
            'status': self.status,
            'progress': self.progress,
            'message': self.message,
            'result': self.result,
            'error': self.error,
            'created_at': self.created_at.isoformat(),
            'updated_at': self.updated_at.isoformat(),
            'files': self.files
        }


class TaskManager:
    def __init__(self, result_dir, expire_time=3600):
        self.tasks = {}
        self.result_dir = result_dir
        self.expire_time = expire_time
        self._lock = threading.Lock()
        self._cleanup_thread = None
        self._start_cleanup()

    def _start_cleanup(self):
        def cleanup_loop():
            while True:
                time.sleep(300)
                self._cleanup_expired_tasks()
        
        self._cleanup_thread = threading.Thread(target=cleanup_loop, daemon=True)
        self._cleanup_thread.start()

    def _cleanup_expired_tasks(self):
        now = datetime.now()
        expired_ids = []
        
        with self._lock:
            for task_id, task in self.tasks.items():
                if task.status in [Task.STATUS_COMPLETED, Task.STATUS_FAILED]:
                    if now - task.updated_at > timedelta(seconds=self.expire_time):
                        expired_ids.append(task_id)
            
            for task_id in expired_ids:
                del self.tasks[task_id]

    def create_task(self, task_type, params=None):
        task = Task(task_type, params)
        
        task_dir = os.path.join(self.result_dir, task.id)
        os.makedirs(task_dir, exist_ok=True)
        task.result_dir = task_dir
        
        with self._lock:
            self.tasks[task.id] = task
        
        return task

    def get_task(self, task_id):
        with self._lock:
            return self.tasks.get(task_id)

    def update_task(self, task_id, **kwargs):
        with self._lock:
            task = self.tasks.get(task_id)
            if task:
                task.update(**kwargs)
                return task
        return None

    def run_task_async(self, task_type, params, func):
        task = self.create_task(task_type, params)
        
        def run():
            try:
                self.update_task(task.id, status=Task.STATUS_RUNNING, progress=5, message='开始处理...')
                result = func(task, self)
                self.update_task(task.id, status=Task.STATUS_COMPLETED, progress=100, message='处理完成', result=result)
            except Exception as e:
                self.update_task(task.id, status=Task.STATUS_FAILED, progress=0, error=str(e), message=f'处理失败: {str(e)}')
        
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        
        return task

    def list_tasks(self, status=None):
        with self._lock:
            if status:
                return [t for t in self.tasks.values() if t.status == status]
            return list(self.tasks.values())

    def delete_task(self, task_id):
        with self._lock:
            if task_id in self.tasks:
                del self.tasks[task_id]
                return True
        return False

    def add_task_file(self, task_id, filepath):
        with self._lock:
            task = self.tasks.get(task_id)
            if task:
                task.files.append(filepath)
                return True
        return False
