# -*- coding: utf-8 -*-
# @Author: Wxt
# @Date: 2026-12
# @Description: 本项目仅用于 Python 网络请求、网页解析技术学习演示
# 用途：学习 HTTP 接口、cookie/token 认证、接口分析、GUI开发；禁止用于刷课、代刷、批量提交作业等违规行为
# 风险提示：
# 1. 平台有反爬、风控，频繁请求会被限流、封禁账号；程序内置延时，请勿修改为极小值
# 2. 请勿将自己的 Authorization Token、账号信息提交到代码仓库，Token具有登录权限，泄露会有账号风险
# 3. 遵守平台用户协议、学校管理规定，仅用于个人学习研究
# 使用说明：浏览器F12抓包，从进去作业界面前切到network找到新生成的name点击进去获取 Authorization 字段；获取 homeworkId、ocId
import sys
import os
import re
import time
import json
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse
from PyQt5.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
                             QPushButton, QLineEdit, QFileDialog, QTextEdit, QLabel, QMessageBox)
from PyQt5.QtCore import Qt, QThread, pyqtSignal

# ================= 工具函数（完全沿用原有逻辑） =================
def sanitize_filename(filename):
    if filename is None:
        filename = "untitled"
    filename = str(filename)
    filename = re.sub(r'[<>:"/\\|?*\s]', '_', filename)
    filename = re.sub(r'_+', '_', filename)
    return filename[:100]

def safe_html_to_text(raw_val):
    """安全转换，兼容 None / int / str / 数组，去除HTML标签提取纯文本"""
    if raw_val is None:
        return ""
    if isinstance(raw_val, list):
        return "\n".join([safe_html_to_text(item) for item in raw_val])
    s = str(raw_val)
    soup = BeautifulSoup(s, "html.parser")
    return soup.get_text(strip=True)

def extract_image_urls_from_html(html_content):
    if html_content is None:
        html_content = ""
    if isinstance(html_content, list):
        all_urls = []
        for item in html_content:
            all_urls.extend(extract_image_urls_from_html(item))
        return list(set(all_urls))
    html_content = str(html_content)
    if not isinstance(html_content, str) or len(html_content.strip()) == 0:
        return []
    soup = BeautifulSoup(html_content, 'html.parser')
    imgs = soup.find_all("img")
    urls = []
    for img in imgs:
        src = img.get("src", "").strip()
        if src:
            urls.append(src)
    return list(set(urls))

def download_image(url, save_path, headers):
    try:
        resp = requests.get(url, headers=headers, stream=True, timeout=20)
        resp.raise_for_status()
        with open(save_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=8192):
                f.write(chunk)
        return True
    except Exception as e:
        return False

# ================= 后台工作线程（网络IO，防止GUI卡死） =================
class ExportWorker(QThread):
    log_signal = pyqtSignal(str)
    finish_signal = pyqtSignal(bool, str)

    def __init__(self, homework_id, oc_id, auth_token, base_api_url, output_dir):
        super().__init__()
        self.HOMEWORK_ID = homework_id
        self.OC_ID = oc_id
        self.AUTHORIZATION_TOKEN = auth_token
        self.BASE_API_URL = base_api_url
        self.BASE_OUTPUT_DIR = output_dir

        self.API_HEADERS = {
            "accept": "application/json, text/plain, */*",
            "accept-language": "zh",
            "authorization": self.AUTHORIZATION_TOKEN,
            "origin": "https://utest.ulearning.cn",
            "referer": "https://utest.ulearning.cn/",
            "sec-ch-ua": "\"Google Chrome\";v=\"137\", \"Chromium\";v=\"137\", \"Not/A)Brand\";v=\"24\"",
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": "\"Windows\"",
            "sec-fetch-dest": "empty",
            "sec-fetch-mode": "cors",
            "sec-fetch-site": "same-site",
            "sec-gpc": "1",
            "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
        }
        self.IMAGE_DOWNLOAD_HEADERS = {"User-Agent": self.API_HEADERS["user-agent"]}

    def log(self, msg):
        self.log_signal.emit(msg)

    def get_homework_info(self, hw_id, oc_id, auth_token):
        url = f"{self.BASE_API_URL}/quiz/homework/stu/info?homeworkId={hw_id}&ocId={oc_id}&inlet=1"
        hdr = self.API_HEADERS.copy()
        hdr["authorization"] = auth_token
        try:
            resp = requests.get(url, headers=hdr, timeout=15)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            self.log(f"【接口异常】获取作业基础信息异常:{e}")
            return None

    def get_answer_records(self, hw_id, oc_id, auth_token):
        url = f"{self.BASE_API_URL}/quiz/homework/stu/answer/records?homeworkId={hw_id}&ocId={oc_id}"
        hdr = self.API_HEADERS.copy()
        hdr["authorization"] = auth_token
        try:
            resp = requests.get(url, headers=hdr, timeout=15)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            self.log(f"【接口异常】获取作答记录列表异常:{e}")
            return None

    def get_record_detail(self, record_id, auth_token):
        url = f"{self.BASE_API_URL}/quiz/homework/stu/record/{record_id}/answer/record"
        hdr = self.API_HEADERS.copy()
        hdr["authorization"] = auth_token
        try:
            resp = requests.get(url, headers=hdr, timeout=15)
            resp.raise_for_status()
            time.sleep(0.3)
            return resp.json()
        except Exception as e:
            self.log(f"【接口异常】获取record {record_id}详情异常:{e}")
            return None

    def run(self):
        try:
            self.log("==== 开始导出作业 ====")
            # 1 获取作业基础信息
            hw_info_json = self.get_homework_info(self.HOMEWORK_ID, self.OC_ID, self.AUTHORIZATION_TOKEN)
            if not hw_info_json or hw_info_json.get("code") != 1:
                self.log("【错误】获取作业基础信息失败！检查token、homeworkId、ocId、API地址")
                self.finish_signal.emit(False, "")
                return

            hw_data = hw_info_json["result"]["quizHomeworkBaseInfoDTO"]
            hw_title = hw_data.get("homeworkTitle", "UnknownHomework")
            safe_title = sanitize_filename(hw_title)
            out_dir_name = f"hw_{self.HOMEWORK_ID}_{safe_title}"
            out_dir = os.path.join(self.BASE_OUTPUT_DIR, out_dir_name)
            images_dir = os.path.join(out_dir, "images")
            os.makedirs(images_dir, exist_ok=True)
            self.log(f"输出文件夹：{os.path.abspath(out_dir)}")

            # 保存原始json
            with open(os.path.join(out_dir, "hw_info_raw.json"), "w", encoding="utf-8") as f:
                json.dump(hw_info_json, f, ensure_ascii=False, indent=2)

            # 2 获取作答记录
            record_list_json = self.get_answer_records(self.HOMEWORK_ID, self.OC_ID, self.AUTHORIZATION_TOKEN)
            if not record_list_json or record_list_json.get("code") != 1:
                self.log("【错误】获取作答记录失败！")
                self.finish_signal.emit(False, "")
                return
            records = record_list_json["result"]
            with open(os.path.join(out_dir, "answer_records_raw.json"), "w", encoding="utf-8") as f:
                json.dump(record_list_json, f, ensure_ascii=False, indent=2)

            if len(records) == 0:
                self.log("【错误】没有找到作答记录，作业未提交，不能导出。")
                self.finish_signal.emit(False, "")
                return
            main_record_id = records[0]["id"]
            self.log(f"使用作答记录ID：{main_record_id}")

            detail_json = self.get_record_detail(main_record_id, self.AUTHORIZATION_TOKEN)
            if not detail_json or detail_json.get("code") != 1:
                self.log("【错误】获取作答详情失败")
                self.finish_signal.emit(False, "")
                return
            with open(os.path.join(out_dir, "record_detail_raw.json"), "w", encoding="utf-8") as f:
                json.dump(detail_json, f, ensure_ascii=False, indent=2)

            res_data = detail_json["result"]
            question_all = res_data.get("answerRecordDTOList", [])
            if len(question_all) == 0:
                self.log("【严重警告】没有读取到任何题目！")
                self.finish_signal.emit(False, "")
                return
            self.log(f"成功读取题目总数：{len(question_all)}")

            total_md_lines = []
            total_md_lines.append(f"# {hw_title}")
            total_md_lines.append(f"- 作业ID：{self.HOMEWORK_ID}")
            total_md_lines.append(f"- 题目总数：{len(question_all)}")
            total_md_lines.append("---\n")
            downloaded_set = set()

            for q_idx, q_obj in enumerate(question_all):
                q_no = q_idx + 1
                q_id = q_obj.get("questionID", f"unknown_{q_no}")
                self.log(f"处理题目 {q_no}/{len(question_all)}  questionID={q_id}")

                title_html = q_obj.get("title", "")
                options = q_obj.get("choiceItemList") or []
                correct_ans_html = q_obj.get("correctAnswer", "")
                analysis_html = q_obj.get("correctReply", "")
                user_answer_html = q_obj.get("studentAnswer", "")

                img_counter = 1
                def collect_imgs(html_content, prefix):
                    nonlocal img_counter
                    urls = extract_image_urls_from_html(html_content)
                    for u in urls:
                        if u in downloaded_set:
                            continue
                        parsed = urlparse(u)
                        base_name = os.path.basename(parsed.path)
                        _, ext = os.path.splitext(base_name)
                        if not ext or len(ext) > 5:
                            ext = ".png"
                        local_name = f"q{q_no}_{prefix}_{img_counter}{ext}"
                        local_path = os.path.join(images_dir, local_name)
                        ok = download_image(u, local_path, self.IMAGE_DOWNLOAD_HEADERS)
                        if ok:
                            downloaded_set.add(u)
                            img_counter += 1
                collect_imgs(title_html, "title")
                for opt_idx, opt in enumerate(options):
                    collect_imgs(opt.get("title", ""), f"opt{opt_idx+1}")
                collect_imgs(correct_ans_html, "ans")
                collect_imgs(analysis_html, "analysis")

                total_md_lines.append(f"## 第 {q_no} 题 (ID: {q_id})")
                total_md_lines.append("**题干**")
                total_md_lines.append(safe_html_to_text(title_html))
                total_md_lines.append("\n**选项**")
                if options:
                    for opt in options:
                        opt_text = safe_html_to_text(opt.get("title", ""))
                        total_md_lines.append(f"- {opt_text}")
                else:
                    total_md_lines.append("- 无选项")
                total_md_lines.append("\n**你的作答**")
                total_md_lines.append(safe_html_to_text(user_answer_html))
                total_md_lines.append("\n**标准答案**")
                total_md_lines.append(safe_html_to_text(correct_ans_html))
                total_md_lines.append("\n**解析**")
                total_md_lines.append(safe_html_to_text(analysis_html))
                total_md_lines.append("\n---\n")
                time.sleep(0.15)

            summary_md_path = os.path.join(out_dir, "作业全部题目汇总.md")
            with open(summary_md_path, "w", encoding="utf-8") as f:
                f.write("\n".join(total_md_lines))

            self.log(f"\n✅全部处理完成！")
            self.log(f"输出目录：{os.path.abspath(out_dir)}")
            self.log(f"汇总文档：{os.path.abspath(summary_md_path)}")
            self.finish_signal.emit(True, os.path.abspath(out_dir))
        except Exception as e:
            self.log(f"程序异常：{str(e)}")
            self.finish_signal.emit(False, "")

# ================= 主GUI窗口 =================
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("优学院作业导出工具【学习演示】")
        self.resize(860, 620)
        self.worker = None
        self.init_ui()

    def init_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        # 输入项
        layout.addWidget(QLabel("1. homeworkId（抓包接口中获取作业ID）"))
        self.edit_hw_id = QLineEdit()
        self.edit_hw_id.setPlaceholderText("例如：123456")
        layout.addWidget(self.edit_hw_id)

        layout.addWidget(QLabel("2. ocId（课程OC编号）"))
        self.edit_oc_id = QLineEdit()
        self.edit_oc_id.setPlaceholderText("例如：987654")
        layout.addWidget(self.edit_oc_id)

        layout.addWidget(QLabel("3. Authorization Token（请求头Authorization，不要带Bearer前缀）"))
        self.edit_token = QLineEdit()
        self.edit_token.setPlaceholderText("复制F12网络请求头里面的authorization值")
        layout.addWidget(self.edit_token)

        layout.addWidget(QLabel("4. Base Api Url（接口域名，例 https://utest.ulearning.cn）"))
        self.edit_base_api = QLineEdit()
        self.edit_base_api.setText("https://utest.ulearning.cn")
        layout.addWidget(self.edit_base_api)

        h_layout_out = QHBoxLayout()
        h_layout_out.addWidget(QLabel("5.输出保存目录"))
        self.edit_outdir = QLineEdit()
        self.edit_outdir.setPlaceholderText("选择输出文件夹")
        btn_select_out = QPushButton("选择文件夹")
        btn_select_out.clicked.connect(self.select_output_dir)
        h_layout_out.addWidget(self.edit_outdir)
        h_layout_out.addWidget(btn_select_out)
        layout.addLayout(h_layout_out)

        # 按钮行
        h_btn_layout = QHBoxLayout()
        self.btn_start = QPushButton("开始导出作业")
        self.btn_start.clicked.connect(self.start_export)
        h_btn_layout.addWidget(self.btn_start)
        layout.addLayout(h_btn_layout)

        # 日志输出框
        layout.addWidget(QLabel("运行日志："))
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setPlaceholderText("运行信息会在这里打印...\n⚠️提示：只能导出【已经提交】的作业，未提交没有作答记录无法导出\n⚠️Token会过期，失效需要重新抓包复制")
        layout.addWidget(self.log_text)

    def select_output_dir(self):
        dir_path = QFileDialog.getExistingDirectory(self, "选择输出保存文件夹")
        if dir_path:
            self.edit_outdir.setText(dir_path)

    def log_append(self, msg):
        self.log_text.append(msg)

    def start_export(self):
        hw_id = self.edit_hw_id.text().strip()
        oc_id = self.edit_oc_id.text().strip()
        token = self.edit_token.text().strip()
        base_api = self.edit_base_api.text().strip()
        out_dir = self.edit_outdir.text().strip()

        if not all([hw_id, oc_id, token, base_api, out_dir]):
            QMessageBox.warning(self, "参数不全", "请填写全部输入项并选择输出文件夹！")
            return
        if not os.path.isdir(out_dir):
            QMessageBox.warning(self, "目录错误", "输出目录不存在！")
            return

        self.btn_start.setEnabled(False)
        self.log_text.clear()

        self.worker = ExportWorker(hw_id, oc_id, token, base_api, out_dir)
        self.worker.log_signal.connect(self.log_append)
        self.worker.finish_signal.connect(self.on_export_finish)
        self.worker.start()

    def on_export_finish(self, success, out_path):
        self.btn_start.setEnabled(True)
        if success:
            QMessageBox.information(self, "完成", f"导出完成！\n输出位置：{out_path}")
        else:
            QMessageBox.critical(self, "失败", "导出失败，请查看日志排查参数、token、网络问题")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec_())
