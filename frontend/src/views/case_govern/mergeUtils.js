/**
 * 思维导图节点树三方合并（base / server / mine）。
 *
 * 用于多页签同时编辑同一用例时，B 保存冲突后的自动合并：
 * - base    ：B 加载该用例时的快照
 * - server  ：A 保存后服务器上的最新树（含节点 id）
 * - mine    ：B 当前编辑的树（含节点 id）
 *
 * 合并规则：
 * - 节点字段相同（base==server==mine）→ 无冲突，取 server/mine 均可
 * - 只有 server 改 → 用 server
 * - 只有 mine 改 → 用 mine
 * - server 和 mine 都改，且改得不一样 → 冲突（整节点冲突）
 * - 新增/删除按 id 判断，单向新增/删除不算冲突；双向冲突才记录
 *
 * 返回 { mergedTree, conflicts }，conflicts 元素：
 *   { id, title, serverTitle, mineTitle, serverNode, mineNode, action }
 */

function nodeKey(id) {
  // 新节点 id 可能是字符串临时 id（n_xxx）或 null，统一映射
  return id == null ? null : String(id)
}

function fieldsEqual(a, b) {
  return a.title === b.title
    && a.node_type === b.node_type
    && !!a.is_smoke === !!b.is_smoke
    && (a.exec_result || '') === (b.exec_result || '')
    && !!a.collapsed === !!b.collapsed
    && (a.image || '') === (b.image || '')
}

function cloneNode(n) {
  return {
    id: n.id,
    title: n.title || '',
    node_type: n.node_type || 'case',
    is_smoke: !!n.is_smoke,
    exec_result: n.exec_result || '',
    collapsed: !!n.collapsed,
    image: n.image || '',
    children: [],
  }
}

export function mergeTrees(base, server, mine) {
  const conflicts = []

  /**
   * 合并单个节点的字段（不含 children），返回 { node, conflict }。
   * 前提：该节点在 base/server/mine 三边中至少存在，且不是「仅一边存在」的增删情况
   * （增删在 mergeNode 的存在性分支里已处理）。
   */
  function mergeNodeContent(b, s, m, key) {
    const title = (m && m.title) || (s && s.title) || (b && b.title) || ''
    const node = cloneNode(s || m || b || { title })
    node.id = (m && m.id != null) ? m.id : ((s && s.id != null) ? s.id : (b && b.id != null ? b.id : null))

    // 只有 server 存在（A 新增）或只有 mine 存在（B 新增）时，不存在「两边都改」的冲突
    if (!s || !m) {
      node.title = title
      node.node_type = (m && m.node_type) || (s && s.node_type) || 'case'
      node.is_smoke = !!(m ? m.is_smoke : s.is_smoke)
      node.exec_result = (m ? m.exec_result : s.exec_result) || ''
      node.collapsed = !!(m ? m.collapsed : s.collapsed)
      node.image = (m ? m.image : s.image) || ''
      return { node, conflict: null }
    }

    // b 可能为 undefined：当该节点是双方都「新增」的同 id 节点（理论上不会发生，
    // 因为 id 全局唯一；但 null id 新节点可能出现，此时 b 无，直接保留 mine）。
    if (!b) {
      node.title = m.title || s.title || ''
      node.node_type = m.node_type || 'case'
      node.is_smoke = !!m.is_smoke
      node.exec_result = m.exec_result || ''
      node.collapsed = !!m.collapsed
      node.image = m.image || ''
      return { node, conflict: null }
    }

    const serverChanged = !fieldsEqual(b, s)
    const mineChanged = !fieldsEqual(b, m)
    const serverMineSame = fieldsEqual(s, m)

    if (!serverChanged && !mineChanged) {
      node.title = s.title || ''
      node.node_type = s.node_type || 'case'
      node.is_smoke = !!s.is_smoke
      node.exec_result = s.exec_result || ''
      node.collapsed = !!s.collapsed
      node.image = s.image || ''
      return { node, conflict: null }
    }
    if (serverChanged && !mineChanged) {
      node.title = s.title || ''
      node.node_type = s.node_type || 'case'
      node.is_smoke = !!s.is_smoke
      node.exec_result = s.exec_result || ''
      node.collapsed = !!s.collapsed
      node.image = s.image || ''
      return { node, conflict: null }
    }
    if (!serverChanged && mineChanged) {
      node.title = m.title || ''
      node.node_type = m.node_type || 'case'
      node.is_smoke = !!m.is_smoke
      node.exec_result = m.exec_result || ''
      node.collapsed = !!m.collapsed
      node.image = m.image || ''
      return { node, conflict: null }
    }

    // 两边都改了且内容不同 → 冲突
    if (serverMineSame) {
      node.title = s.title || ''
      node.node_type = s.node_type || 'case'
      node.is_smoke = !!s.is_smoke
      node.exec_result = s.exec_result || ''
      node.collapsed = !!s.collapsed
      node.image = s.image || ''
      return { node, conflict: null }
    }

    const conflict = {
      id: key,
      title: (b && b.title) || (m && m.title) || (s && s.title) || '',
      serverTitle: (s && s.title) || '',
      mineTitle: (m && m.title) || '',
      serverNode: cloneNode(s),
      mineNode: cloneNode(m),
      action: 'edit',
    }
    // 默认保留 mine（B 的），用户可在冲突列表调整
    node.title = m.title || ''
    node.node_type = m.node_type || 'case'
    node.is_smoke = !!m.is_smoke
    node.exec_result = m.exec_result || ''
    node.collapsed = !!m.collapsed
    node.image = m.image || ''
    return { node, conflict }
  }

  /**
   * 判断节点 id 是否为「数据库数字 id」（含数字字符串）。
   * 非数字（null / 临时 id n_xxx）视为「新节点」，合并时独立保留、不按 id 匹配。
   */
  function isNumericId(id) {
    if (id == null) return false
    return /^\d+$/.test(String(id))
  }

  /**
   * 合并子节点列表（按父节点上下文，避免跨父节点串位）。
   * 返回合并后的子节点数组。
   *
   * 关键：数字 id 节点按 id 精确匹配；非数字 id（null）的新节点各自独立保留，
   * 绝不放进 Map 用 null 作 key（否则同父节点下多个新节点会互相覆盖丢失）。
   */
  function mergeChildrenList(baseChildren, serverChildren, mineChildren) {
    const bList = baseChildren || []
    const sList = serverChildren || []
    const mList = mineChildren || []
    const merged = []

    // 数字 id 节点按 id 建索引（只索引数据库已有节点）
    const bById = new Map()
    bList.forEach((c) => { if (isNumericId(c.id)) bById.set(nodeKey(c.id), c) })
    const sById = new Map()
    sList.forEach((c) => { if (isNumericId(c.id)) sById.set(nodeKey(c.id), c) })
    const mById = new Map()
    mList.forEach((c) => { if (isNumericId(c.id)) mById.set(nodeKey(c.id), c) })

    // 新节点（null 或临时 id）按出现顺序收集，独立合并
    const sNew = sList.filter((c) => !isNumericId(c.id))
    const mNew = mList.filter((c) => !isNumericId(c.id))

    /**
     * 兜底配对：服务端「本次新增」的节点（数字 id、base 中不存在）与本地仍是临时 id 的节点，
     * 若同父且归一化标题相同，视为同一逻辑节点。
     *
     * 触发背景：保存成功后 id 回写失败 / 保存失败后重试时，同一节点在服务端已有数字 id、
     * 在本地仍是临时 id。若不配对，会按「server 新增 + mine 新增」各保留一份，
     * 表现为父节点下出现两个同名节点、其中一份没有子节点。
     */
    const pairByKey = new Map() // server 数字 id key → mine 临时节点
    const pairedMine = new Set()
    for (const sNode of sList) {
      if (!isNumericId(sNode.id)) continue
      const key = nodeKey(sNode.id)
      if (bById.has(key)) continue // base 已存在 → 不是新增，不参与配对
      const sTitle = normalizedTitle(sNode)
      const mNode = mNew.find((m) => !pairedMine.has(m) && normalizedTitle(m) === sTitle)
      if (!mNode) continue
      pairByKey.set(key, mNode)
      pairedMine.add(mNode)
    }

    // 1) 先合并「数字 id」节点（按 id 匹配，含 base 三态判断）
    const allNumericKeys = new Set([...bById.keys(), ...sById.keys(), ...mById.keys()])
    const handled = new Set()
    for (const key of allNumericKeys) {
      if (handled.has(key)) continue
      const b = bById.get(key)
      const s = sById.get(key)
      const m = mById.get(key)
      const paired = pairByKey.get(key)
      if (paired) {
        // 已配对：id 用服务端的，内容用本地最新的，子节点继续递归合并
        const out = cloneNode(paired)
        out.id = s.id
        out.children = mergeChildrenList([], (s && s.children) || [], paired.children)
        merged.push(out)
      } else {
        const child = mergeNode(b, s, m, key)
        if (child) merged.push(child)
      }
      handled.add(key)
    }

    // 2) 再合并「新节点」：server 的新节点（A 新增）与 mine 的新节点（B 新增）
    //    各自独立保留，不互相配对、不串位（已配对的 mine 节点不再重复输出）。
    for (const sNode of sNew) {
      const child = mergeNode(undefined, sNode, undefined, nodeKey(sNode.id))
      if (child) merged.push(child)
    }
    for (const mNode of mNew) {
      if (pairedMine.has(mNode)) continue
      const child = mergeNode(undefined, undefined, mNode, nodeKey(mNode.id))
      if (child) merged.push(child)
    }

    return merged
  }

  /**
   * 合并单个节点（含存在性判断 + 字段合并 + 子节点递归）。
   * 返回合并后的节点（可含 children），或 null（该节点应被删除）。
   */
  function mergeNode(b, s, m, key) {
    // 三边都不存在 → 删除
    if (!s && !m) return null

    // server 无、mine 有
    if (!s && m) {
      if (b) {
        // base 有 → 该节点被 A 删除，B 侧还有
        if (fieldsEqual(b, m)) {
          // B 没改该节点 → 尊重 A 的删除
          return null
        }
        // A 删除了、B 又改了 → 冲突（默认保留 mine，让用户决定）
        conflicts.push({
          id: key,
          title: (m && m.title) || (b && b.title) || '',
          serverTitle: '(已删除)',
          mineTitle: (m && m.title) || '',
          serverNode: null,
          mineNode: cloneNode(m),
          action: 'delete',
        })
        const out = cloneNode(m)
        out.children = mergeChildrenList([], [], m.children)
        return out
      }
      // base 无 → B 新增 → 保留 mine
      const out = cloneNode(m)
      out.children = mergeChildrenList([], [], m.children)
      return out
    }

    // server 有、mine 无
    if (s && !m) {
      if (b) {
        // base 有 → 该节点被 B 删除，A 侧还有
        if (fieldsEqual(b, s)) {
          // A 没改该节点 → 尊重 B 的删除
          return null
        }
        // B 删除了、A 又改了 → 冲突（默认保留 mine=删除，让用户决定）
        conflicts.push({
          id: key,
          title: (b && b.title) || (s && s.title) || '',
          serverTitle: (s && s.title) || '',
          mineTitle: '(已删除)',
          serverNode: cloneNode(s),
          mineNode: null,
          action: 'delete',
        })
        return null
      }
      // base 无 → A 新增 → 保留 server
      const out = cloneNode(s)
      out.children = mergeChildrenList([], s.children, [])
      return out
    }

    // 两边都有 → 合并字段 + 递归子节点
    const { node, conflict } = mergeNodeContent(b, s, m, key)
    if (conflict) conflicts.push(conflict)
    node.children = mergeChildrenList(b ? b.children : [], s.children, m.children)
    return node
  }

  // 根节点：三边根节点视为同一节点（id 可能都为 null），直接合并
  const rootKey = nodeKey(mine.id != null ? mine.id : (server.id != null ? server.id : base.id))
  const root = mergeNode(base, server, mine, rootKey)
  const finalRoot = root || cloneNode(server || mine || base || { title: '', children: [] })
  return { mergedTree: finalRoot, conflicts }
}

/**
 * 服务端会把「无标题且无图片」的节点标题归一为「未命名」，比较内容时需同样归一。
 */
function normalizedTitle(n) {
  return (!n.title && !n.image) ? '未命名' : (n.title || '')
}

/**
 * 两棵树内容是否一致（忽略节点 id，子节点按顺序递归比较）。
 * 用于判断「服务端树是否就是本地刚提交的内容」（如响应丢失后自己的提交已落库）。
 */
export function treeContentEqual(a, b) {
  if (!a || !b) return a === b
  if (normalizedTitle(a) !== normalizedTitle(b)) return false
  if (!fieldsEqual({ ...a, title: normalizedTitle(a) }, { ...b, title: normalizedTitle(b) })) return false
  const ac = a.children || []
  const bc = b.children || []
  if (ac.length !== bc.length) return false
  return ac.every((c, i) => treeContentEqual(c, bc[i]))
}

/**
 * 两棵树结构是否一致（只比较层级与每层节点数量，忽略 id 与字段内容）。
 * 服务端保存后返回的树与提交树结构一致时，可按先序位置安全地回写节点 id。
 */
export function treeShapeEqual(a, b) {
  if (!a || !b) return false
  const ac = a.children || []
  const bc = b.children || []
  if (ac.length !== bc.length) return false
  return ac.every((c, i) => treeShapeEqual(c, bc[i]))
}

/** 按先序收集节点，用于按位置对齐两棵内容一致的树。 */
export function collectNodes(node, out = []) {
  if (!node) return out
  out.push(node)
  ;(node.children || []).forEach((c) => collectNodes(c, out))
  return out
}

/**
 * 把服务端分配的 id 回写到本地节点。
 * liveNodes 与 serverNodes 必须是同一棵树（内容一致）的先序列表，由调用方保证。
 */
export function applyServerIds(liveNodes, serverNodes) {
  const n = Math.min(liveNodes.length, serverNodes.length)
  for (let i = 0; i < n; i += 1) {
    if (serverNodes[i].id != null) liveNodes[i].id = serverNodes[i].id
  }
}

/**
 * 为节点补齐渲染用的稳定 key（_k），递归处理整棵树，已有 _k 的节点保持不变。
 * _k 与数据库 id 解耦：保存后服务端回写数字 id 不会改变 _k，节点组件不会被重建，编辑焦点不丢失。
 * _k 不参与序列化（serializeNode 不输出）与合并比较。
 */
let keySeq = 0
export function ensureNodeKeys(node) {
  if (!node) return node
  if (node._k == null) {
    keySeq += 1
    node._k = `k${keySeq}`
  }
  ;(node.children || []).forEach(ensureNodeKeys)
  return node
}
