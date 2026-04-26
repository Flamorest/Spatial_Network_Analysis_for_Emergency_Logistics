# Emergency Logistics Spatial Model

一个基于 ArcGIS Network Analyst 与 Python 的应急物流空间模型项目，用于模拟灾后道路受损条件下的人道主义物资分发、地面路径组织与无人机兜底配送。
本项目主要展示空间网络分析、分发点选择、OD 可达性分类、无人机配送线路构建，以及 Python 自动制图与表格整理能力。

---

## 项目背景

在灾害发生后，道路网络可能出现中断、通行能力下降或局部不可达等问题。应急物流需要在有限资源条件下，快速判断：
- 哪些需求点仍可通过地面道路覆盖；
- 哪些区域需要设置中转分发点；
- 哪些需求点需要无人机进行补充配送；
- 如何将路径分析、服务区计算和配送结果转化为可解释的空间图件。
本项目围绕这一问题，构建了一套从数据准备、道路中断模拟、选址分配、OD 分类、地面服务路径到无人机兜底配送的完整分析流程。

---

## 技术栈
- ArcGIS 10.8
- ArcGIS Network Analyst
- Python 2.7 / arcpy
- Python 3.11
- GeoPandas
- Pandas
- Matplotlib
- Shapely
- OpenPyXL

---

## 项目结构

```text
Emergency_Logistics_Spatial_Model/
│
├── README.md
├── requirements.txt
├── .gitignore
│
├── code/                 # Python 脚本
├── data/                 # 输入数据说明与示例数据
├── data_process/         # 各阶段分析输出
├── network/              # 网络分析相关说明
└── docs/                 # PPT、制图成果与 ArcMap 文档