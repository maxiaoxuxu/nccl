# -*- coding: utf-8 -*-
# 由原 data/env-core.js / env-debug.js 转换而来（手写的环境变量说明）
MODULE = '配置文件加载'
INTRO = ''
E = {}

E['NCCL_CONF_FILE'] = {'d': '未设置 ＝ 读取 ~/.nccl.conf；之后总会再读 /etc/nccl.conf',
 'e': '<code>export NCCL_CONF_FILE=/path/to/my.conf</code>，文件内容例如：<br><code>NCCL_DEBUG=INFO</code><br><code>NCCL_IB_DISABLE=0</code>',
 'file': 'src/misc/param.cc · initEnvFunc()',
 's': '指定 NCCL 配置文件的位置（让你把一堆环境变量写进文件，而不是每次 export）。',
 't': '文件路径（字符串）',
 'x': '<p>配置文件每行写 <code>变量名=值</code>，<code>#</code> 开头是注释。读取顺序：</p><ol class="flow"><li>如果设置了 <code>NCCL_CONF_FILE</code>（且非空），读这个文件；否则读 '
      '<code>~/.nccl.conf</code>（用户主目录）。</li><li>无论如何，再读 <code>/etc/nccl.conf</code>（系统级）。</li></ol><p><b>优先级（来自源码 <code>setenv(…, 0)</code>）：</b>最后一个参数 0 '
      '表示"已存在就不覆盖"。所以：<b>命令行 export 的值 &gt; 用户级配置文件 &gt; /etc/nccl.conf</b>。注意：这个变量本身必须通过真正的环境变量设置（配置文件里写它没意义，因为它是用来找配置文件的）。</p>'}
