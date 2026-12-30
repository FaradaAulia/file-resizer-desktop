"""Simple desktop GUI application for resizing/compressing JPG, PNG, WEBP, PDF, etc."""

from __future__ import annotations

import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from resizer import SUPPORTED_EXTENSIONS, format_size, process_file


class FileResizerApp(tk.Tk):
    """Main desktop window for the File Resizer application."""

    def __init__(self) -> None:
        super().__init__()
        self.title("File Resizer Sederhana (JPG, PNG, WEBP, PDF)")
        self.geometry("760x560")
        self.minsize(680, 500)

        self.selected_files: list[Path] = []
        self.is_processing = False

        self.mode_var = tk.StringVar(value="target")
        self.target_kb_var = tk.IntVar(value=300)
        self.quality_var = tk.IntVar(value=75)
        self.scale_var = tk.IntVar(value=100)
        self.max_dim_var = tk.IntVar(value=0)
        self.output_dir_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="Siap. Pilih file JPG, PNG, WEBP, atau PDF.")

        self._build_ui()
        self._toggle_mode_fields()

    def _build_ui(self) -> None:
        style = ttk.Style(self)
        if "vista" in style.theme_names():
            style.theme_use("vista")

        main = ttk.Frame(self, padding=14)
        main.pack(fill=tk.BOTH, expand=True)

        # Top file selection bar
        file_bar = ttk.Frame(main)
        file_bar.pack(fill=tk.X, pady=(0, 10))

        ttk.Button(file_bar, text="Pilih File...", command=self._add_files).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(file_bar, text="Hapus Terpilih", command=self._remove_selected).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(file_bar, text="Bersihkan Semua", command=self._clear_files).pack(
            side=tk.LEFT
        )

        # File list table
        list_frame = ttk.LabelFrame(main, text="Daftar File", padding=8)
        list_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        columns = ("name", "orig", "new", "status")
        self.tree = ttk.Treeview(
            list_frame, columns=columns, show="headings", selectmode="extended"
        )
        self.tree.heading("name", text="Nama File")
        self.tree.heading("orig", text="Ukuran Awal")
        self.tree.heading("new", text="Ukuran Akhir")
        self.tree.heading("status", text="Status")

        self.tree.column("name", width=300, anchor=tk.W)
        self.tree.column("orig", width=110, anchor=tk.E)
        self.tree.column("new", width=110, anchor=tk.E)
        self.tree.column("status", width=160, anchor=tk.W)

        scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # Settings frame
        settings = ttk.LabelFrame(main, text="Pengaturan Resize / Kompresi", padding=10)
        settings.pack(fill=tk.X, pady=(0, 10))

        mode_row = ttk.Frame(settings)
        mode_row.pack(fill=tk.X, pady=(0, 8))
        ttk.Radiobutton(
            mode_row,
            text="Target Ukuran Maksimal (KB)",
            variable=self.mode_var,
            value="target",
            command=self._toggle_mode_fields,
        ).pack(side=tk.LEFT, padx=(0, 20))
        ttk.Radiobutton(
            mode_row,
            text="Pengaturan Manual (Kualitas & Skala)",
            variable=self.mode_var,
            value="manual",
            command=self._toggle_mode_fields,
        ).pack(side=tk.LEFT)

        # Target KB frame
        self.target_frame = ttk.Frame(settings)
        self.target_frame.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(self.target_frame, text="Target Maksimal (KB):").pack(
            side=tk.LEFT, padx=(0, 8)
        )
        ttk.Spinbox(
            self.target_frame,
            from_=20,
            to=50000,
            increment=50,
            textvariable=self.target_kb_var,
            width=10,
        ).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Label(
            self.target_frame,
            text="(Otomatis menyesuaikan kualitas & resolusi agar <= target)",
        ).pack(side=tk.LEFT)

        # Manual frame
        self.manual_frame = ttk.Frame(settings)
        self.manual_frame.pack(fill=tk.X, pady=(0, 6))

        ttk.Label(self.manual_frame, text="Kualitas (10-95):").pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Spinbox(
            self.manual_frame, from_=10, to=95, textvariable=self.quality_var, width=6
        ).pack(side=tk.LEFT, padx=(0, 16))

        ttk.Label(self.manual_frame, text="Skala (%):").pack(side=tk.LEFT, padx=(0, 6))
        ttk.Spinbox(
            self.manual_frame, from_=10, to=100, textvariable=self.scale_var, width=6
        ).pack(side=tk.LEFT, padx=(0, 16))

        ttk.Label(self.manual_frame, text="Maks Dimensi (px, 0=abaikan):").pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Spinbox(
            self.manual_frame,
            from_=0,
            to=10000,
            increment=100,
            textvariable=self.max_dim_var,
            width=8,
        ).pack(side=tk.LEFT)

        # Output folder row
        out_row = ttk.Frame(settings)
        out_row.pack(fill=tk.X, pady=(6, 0))
        ttk.Label(out_row, text="Folder Output:").pack(side=tk.LEFT, padx=(0, 8))
        ttk.Entry(out_row, textvariable=self.output_dir_var).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6)
        )
        ttk.Button(out_row, text="Pilih Folder...", command=self._choose_output_dir).pack(
            side=tk.LEFT
        )

        # Action & progress bar
        action_row = ttk.Frame(main)
        action_row.pack(fill=tk.X)

        self.progress = ttk.Progressbar(action_row, mode="determinate")
        self.progress.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 10))

        self.start_btn = ttk.Button(
            action_row, text="Mulai Resize", command=self._start_processing
        )
        self.start_btn.pack(side=tk.RIGHT)

        ttk.Label(main, textvariable=self.status_var).pack(
            anchor=tk.W, pady=(6, 0)
        )

    def _toggle_mode_fields(self) -> None:
        if self.mode_var.get() == "target":
            self.target_frame.pack(fill=tk.X, pady=(0, 6))
            self.manual_frame.pack_forget()
        else:
            self.manual_frame.pack(fill=tk.X, pady=(0, 6))
            self.target_frame.pack_forget()

    def _add_files(self) -> None:
        paths = filedialog.askopenfilenames(
            title="Pilih File Gambar atau PDF",
            filetypes=[
                (
                    "Semua File Didukung",
                    "*.jpg *.jpeg *.png *.webp *.bmp *.tiff *.tif *.pdf",
                ),
                ("Gambar", "*.jpg *.jpeg *.png *.webp *.bmp *.tiff *.tif"),
                ("PDF", "*.pdf"),
                ("Semua File", "*.*"),
            ],
        )
        if not paths:
            return

        added = 0
        for p in paths:
            path = Path(p)
            if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            if path not in self.selected_files:
                self.selected_files.append(path)
                self.tree.insert(
                    "",
                    tk.END,
                    iid=str(path),
                    values=(path.name, format_size(path.stat().st_size), "-", "Menunggu"),
                )
                added += 1

        if not self.output_dir_var.get() and self.selected_files:
            self.output_dir_var.set(str(self.selected_files[0].parent / "hasil_resize"))

        self.status_var.set(f"{added} file ditambahkan. Total: {len(self.selected_files)} file.")

    def _remove_selected(self) -> None:
        for item_id in self.tree.selection():
            self.tree.delete(item_id)
            self.selected_files = [p for p in self.selected_files if str(p) != item_id]

    def _clear_files(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.selected_files.clear()
        self.status_var.set("Daftar file dibersihkan.")

    def _choose_output_dir(self) -> None:
        folder = filedialog.askdirectory(title="Pilih Folder Output")
        if folder:
            self.output_dir_var.set(folder)

    def _start_processing(self) -> None:
        if self.is_processing:
            return
        if not self.selected_files:
            messagebox.showwarning("Peringatan", "Pilih minimal satu file terlebih dahulu.")
            return

        out_dir_str = self.output_dir_var.get().strip()
        if not out_dir_str:
            out_dir = self.selected_files[0].parent / "hasil_resize"
            self.output_dir_var.set(str(out_dir))
        else:
            out_dir = Path(out_dir_str)

        self.is_processing = True
        self.start_btn.configure(state=tk.DISABLED)
        self.progress["maximum"] = len(self.selected_files)
        self.progress["value"] = 0

        thread = threading.Thread(
            target=self._process_worker, args=(out_dir,), daemon=True
        )
        thread.start()

    def _process_worker(self, out_dir: Path) -> None:
        mode = self.mode_var.get()
        quality = self.quality_var.get()
        scale_percent = self.scale_var.get()
        max_dim = self.max_dim_var.get()
        target_kb = self.target_kb_var.get()

        success_count = 0
        for idx, file_path in enumerate(self.selected_files, start=1):
            iid = str(file_path)
            self.after(
                0,
                lambda i=iid, n=file_path.name: (
                    self.tree.set(i, "status", "Memproses..."),
                    self.status_var.set(f"Memproses {n}..."),
                ),
            )
            try:
                _, orig, new = process_file(
                    file_path,
                    out_dir,
                    mode=mode,
                    quality=quality,
                    scale_percent=scale_percent,
                    max_dimension=max_dim,
                    target_kb=target_kb,
                )
                saved_pct = ((orig - new) / orig * 100) if orig > 0 else 0.0
                status_text = f"Selesai (-{saved_pct:.1f}%)" if saved_pct >= 0 else "Selesai"
                self.after(
                    0,
                    lambda i=iid, n_sz=format_size(new), st=status_text: (
                        self.tree.set(i, "new", n_sz),
                        self.tree.set(i, "status", st),
                    ),
                )
                success_count += 1
            except Exception as exc:
                self.after(
                    0,
                    lambda i=iid, err=str(exc): self.tree.set(i, "status", f"Gagal: {err}"),
                )

            self.after(0, lambda v=idx: self.progress.configure(value=v))

        self.after(0, lambda: self._on_finished(success_count, out_dir))

    def _on_finished(self, success_count: int, out_dir: Path) -> None:
        self.is_processing = False
        self.start_btn.configure(state=tk.NORMAL)
        self.status_var.set(
            f"Selesai! {success_count}/{len(self.selected_files)} file berhasil disimpan di {out_dir}"
        )
        if messagebox.askyesno(
            "Selesai",
            f"{success_count} file berhasil diproses.\nBuka folder hasil sekarang?",
        ):
            os.startfile(out_dir)


if __name__ == "__main__":
    app = FileResizerApp()
    app.mainloop()
