"""
飞行棋骰子工具 - GUI界面（暗色紧凑版v4）
"""

import tkinter as tk
from tkinter import ttk
import os
import sys
from typing import Optional, Callable


class DiceToolGUI:
    """飞行棋骰子工具 GUI"""

    def __init__(self,
                 on_dice_select: Callable[[int], None],
                 on_mode_change: Callable[[str], None]):
        self._on_dice_select = on_dice_select
        self._on_mode_change = on_mode_change
        self._six_locked = False
        self._current_dice = None
        self._build_ui()

    def _build_ui(self):
        """构建主界面"""
        self.root = tk.Tk()
        self.root.title('飞行棋骰子工具')
        self.root.geometry('340x380')
        self.root.resizable(False, False)
        self.root.configure(bg='#1e1e1e')

        self._set_icon()
        self.root.after(50, self._set_dark_titlebar)

        # 骰子按钮区(3x3,中心空)
        dice_frame = tk.Frame(self.root, bg='#1e1e1e')
        dice_frame.pack(pady=(12, 8), padx=20, fill='x')
        for col in range(3):
            dice_frame.columnconfigure(col, weight=1)

        self.dice_buttons = {}
        for i in range(1, 7):
            row = (i - 1) // 3
            col = (i - 1) % 3
            btn = tk.Button(
                dice_frame,
                text=str(i),
                font=('微软雅黑', 18, 'bold'),
                height=1,
                relief='flat',
                cursor='hand2',
                bg='#333333',
                fg='white',
                activebackground='#555',
                activeforeground='white',
                command=lambda i=i, self=self: self._on_dice_click(i),
            )
            btn.grid(row=row, column=col, padx=8, pady=6, sticky='ew')
            self.dice_buttons[i] = btn

        # 模式选择区
        mode_frame = tk.Frame(self.root, bg='#1e1e1e')
        mode_frame.pack(pady=(4, 4), padx=14, fill='x')

        # 锁定6点按钮 (状态指示 - 由防封逻辑自动控制,不能手动)
        self.lock6_btn = tk.Button(
            mode_frame,
            text='🔓 6点未锁',
            font=('微软雅黑', 10),
            bg='#444444',
            fg='white',
            relief='flat',
            cursor='arrow',
            state='disabled',  # 禁用点击 - 状态由防封逻辑自动同步
            disabledforeground='white',
        )
        self.lock6_btn.pack(side='left', padx=(0, 8))

        self.mode_var = tk.StringVar(value='K')
        modes = [('K', 'K'), ('R', 'R'), ('D', 'D'), ('J', 'J'), ('QK', 'Q')]
        for text, val in modes:
            rb = tk.Radiobutton(
                mode_frame,
                text=text,
                variable=self.mode_var,
                value=val,
                font=('微软雅黑', 10),
                bg='#1e1e1e',
                fg='white',
                selectcolor='#444444',
                activebackground='#1e1e1e',
                activeforeground='white',
                indicatoron=0,
                padx=8,
                command=lambda v=val: self._on_mode_select(v),
            )
            rb.pack(side='left', padx=2)

        # 状态栏
        self.status_label = tk.Label(
            self.root,
            text='就绪',
            font=('微软雅黑', 9),
            bg='#1e1e1e',
            fg='#aaaaaa',
            anchor='w',
        )
        self.status_label.pack(fill='x', padx=14, pady=(4, 0))

        # 日志区
        log_frame = tk.Frame(self.root, bg='#1e1e1e')
        log_frame.pack(fill='both', expand=True, padx=14, pady=(4, 8))

        scrollbar = tk.Scrollbar(log_frame)
        scrollbar.pack(side='right', fill='y')

        self.log_text = tk.Text(
            log_frame,
            bg='#0e0e0e',
            fg='#cccccc',
            font=('Consolas', 9),
            height=8,
            wrap='word',
            yscrollcommand=scrollbar.set,
            relief='flat',
            state='disabled',
        )
        self.log_text.pack(side='left', fill='both', expand=True)
        scrollbar.config(command=self.log_text.yview)

    def _on_dice_click(self, dice: int):
        """骰子按钮点击"""
        # 取消其他高亮
        for i, btn in self.dice_buttons.items():
            btn.configure(bg='#333333', activebackground='#555')
        # 高亮当前
        self.dice_buttons[dice].configure(bg='#0078d4', activebackground='#1a86d9')
        self._current_dice = dice
        self._on_dice_select(dice)

    def _on_mode_select(self, mode=None):
        """模式切换"""
        if mode is None:
            mode = self.mode_var.get()
        self._on_mode_change(mode)

    def _on_lock6_click(self):
        """锁定/解锁 6点 toggle"""
        self._six_locked = not self._six_locked
        self.set_six_locked(self._six_locked)

    def clear_selection(self):
        """清除骰子高亮"""
        for i, btn in self.dice_buttons.items():
            btn.configure(bg='#333333', activebackground='#555')
        self._current_dice = None

    def set_six_locked(self, locked: bool):
        """锁定6点(锁定时点击6无效)"""
        self._six_locked = locked
        if locked:
            self.lock6_btn.configure(text='🔓 解锁6点', bg='#0078d4')
        else:
            self.lock6_btn.configure(text='🔒 锁定6点', bg='#444444')

    def set_status(self, text: str, color: str = ''):
        """更新状态栏"""
        if color:
            self.status_label.configure(text=text, fg=color)
        else:
            self.status_label.configure(text=text)

    def set_status_color(self, color: str):
        """只改状态栏颜色, 保留文本 (父级调用 pylingual 还原丢了, 补上)"""
        try:
            self.status_label.configure(fg=color)
        except Exception:
            pass

    def log(self, message: str):
        """追加日志"""
        from datetime import datetime
        ts = datetime.now().strftime('%H:%M:%S')
        line = f'[{ts}] {message}\n'
        self._append(line)

    def _append(self, line: str = ''):
        """内部追加日志(线程安全)"""
        self.log_text.configure(state='normal')
        if line:
            self.log_text.insert('end', line)
            self.log_text.see('end')
        self.log_text.configure(state='disabled')

    def run(self):
        """启动 tk mainloop"""
        self.root.mainloop()

    def close(self):
        """关闭 GUI"""
        try:
            self.root.destroy()
        except Exception:
            pass

    def _set_icon(self):
        """设置窗口图标(优先 PIL,fallback iconbitmap)"""
        base_paths = []
        if hasattr(sys, '_MEIPASS'):
            base_paths.append(sys._MEIPASS)
        base_paths.extend([
            os.path.dirname(sys.executable),
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            os.path.dirname(os.path.abspath(__file__)),
        ])

        for base in base_paths:
            icon_path = os.path.join(base, 'plane.ico')
            if not os.path.exists(icon_path):
                continue
            try:
                self.root.iconbitmap(icon_path)
                from PIL import Image, ImageTk
                img = Image.open(icon_path)
                photo = ImageTk.PhotoImage(img.resize((32, 32), Image.LANCZOS))
                self.root.iconphoto(True, photo)
                self._icon_photo = photo
            except Exception:
                # PIL 不可用时只用 .ico bitmap
                self.root.iconbitmap(icon_path)
            break

    def _set_dark_titlebar(self):
        """Windows 暗色标题栏(调用 ctypes)"""
        try:
            import ctypes
            self.root.update_idletasks()
            HWND = ctypes.windll.user32.GetParent(self.root.winfo_id())
            # DWMWA_USE_IMMERSIVE_DARK_MODE = 20
            value = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                HWND, 20, ctypes.byref(value), ctypes.sizeof(value)
            )
        except Exception:
            pass
