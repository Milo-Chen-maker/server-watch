"""Single-purpose sudo signal helper; never accepts shell commands or persists passwords."""
import json
import os
import signal
import subprocess

class SudoError(ValueError):
    def __init__(self, message, code):
        super().__init__(message)
        self.code=code

# Run with the system Python in isolated mode: do not import service-owned modules as root.
SIGNAL_PROGRAM=r'''
import json,os,signal,sys
from pathlib import Path
target=json.loads(sys.argv[1]);sig=int(sys.argv[2]);protected=json.loads(sys.argv[3])
if target['pid']<=1 or target['pid'] in protected or sig not in (signal.SIGTERM,signal.SIGKILL):
    sys.exit(61)
try:
    fd=os.pidfd_open(target['pid'])
    try:
        p=Path('/proc')/str(target['pid']);s=(p/'stat').read_text()
        actual={'pid':target['pid'],'startTicks':s[s.rfind(')')+2:].split()[19],
                'bootId':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'uid':p.stat().st_uid}
        if actual!=target:sys.exit(62)
        signal.pidfd_send_signal(fd,sig)
    finally:os.close(fd)
except (ProcessLookupError,FileNotFoundError):sys.exit(62)
except PermissionError:sys.exit(63)
print('SIGNAL_SENT')
'''

def sudo_signal(target,sig,password):
    if not password or len(password)>1024 or any(c in password for c in '\r\n\0'):
        raise SudoError('请输入有效的 sudo 密码','SUDO_REQUIRED')
    if target['pid'] in (1,os.getpid(),os.getppid()):
        raise SudoError('不能终止管理服务自身','PROTECTED_PROCESS')
    try:
        result=subprocess.run(['/usr/bin/sudo','-k','-S','-p','','--','/usr/bin/python3','-I','-c',
            SIGNAL_PROGRAM,json.dumps(target),str(int(sig)),json.dumps([os.getpid(),os.getppid()])],
            input=password+'\n',text=True,capture_output=True,timeout=15,cwd='/',
            env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LANG':'C'})
    except subprocess.TimeoutExpired:
        raise SudoError('sudo 执行超时，请刷新核对目标状态','SUDO_TIMEOUT') from None
    except FileNotFoundError:
        raise SudoError('服务器未安装 sudo','SUDO_UNAVAILABLE') from None
    finally:
        password=None
    if result.returncode==0 and result.stdout.strip()=='SIGNAL_SENT':return
    if result.returncode==62:raise SudoError('进程已退出或身份变化，请重新核对','PROCESS_CHANGED')
    if result.returncode in (61,63):raise SudoError('目标进程不允许终止','SUDO_DENIED')
    # Do not return sudo stderr: policy hooks could include sensitive information.
    raise SudoError('sudo 密码错误或服务账号没有提权权限，请检查后重试','SUDO_AUTH_FAILED')
