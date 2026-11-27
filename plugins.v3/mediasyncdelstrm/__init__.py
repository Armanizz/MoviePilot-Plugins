import os
import re
import posixpath
import stat
import shutil
import time
from pathlib import Path
from typing import List, Tuple, Dict, Any, Optional

from apscheduler.schedulers.background import BackgroundScheduler

from app import schemas
from app.sdk.config import settings
from app.sdk.events import eventmanager, Event
from app.db.oper.transferhistory import TransferHistoryOper
from app.db.oper.downloadhistory import DownloadHistoryOper
from app.sdk.services import DownloaderHelper
from app.sdk.logging import logger
from app.sdk.plugin import _PluginBase
from app.schemas.types import MessageType, EventType, MediaType, MediaImageType, MediaSource
from app.sdk.utilities import SystemUtils


class MediaSyncDelStrm(_PluginBase):
    # 插件名称
    plugin_name = "媒体文件同步删除魔改版"
    # 插件描述
    plugin_desc = "同步删除历史记录、源文件和下载任务"
    # 插件图标
    plugin_icon = ""
    # 插件版本
    plugin_version = "10.0.2"
    # 插件作者
    plugin_author = "Armanizz"
    # 作者主页
    author_url = "https://github.com/Armanizz"
    # 插件配置项ID前缀
    plugin_config_prefix = "mediasyncdelstrm_"
    # 加载顺序
    plugin_order = 9
    # 可使用的用户级别
    auth_level = 1

    # 私有属性
    _scheduler: Optional[BackgroundScheduler] = None
    _enabled = False
    _sync_type: str = ""
    _notify = False
    _del_source = False
    _del_history = False
    _exclude_path = None
    _library_path = None
    _transferchain = None
    _transferhis = None
    _downloadhis = None
    _default_downloader = None
    _storagechain = None

    def init_plugin(self, config: dict = None):
        self._downloader_helper = DownloaderHelper()
        self._transferhis = TransferHistoryOper()
        self._downloadhis = DownloadHistoryOper()

        # 读取配置
        if config:
            self._enabled = config.get("enabled")
            self._sync_type = config.get("sync_type")
            self._notify = config.get("notify")
            self._del_source = config.get("del_source")
            self._del_history = config.get("del_history")
            self._exclude_path = config.get("exclude_path")
            self._library_path = config.get("library_path")

            # 获取默认下载器
            downloader_services = self._downloader_helper.get_services()
            for downloader_name, downloader_info in downloader_services.items():
                if downloader_info.config.default:
                    self._default_downloader = downloader_name

            # 清理插件历史
            if self._del_history:
                self.del_data(key="history")
                self.update_config({
                    "enabled": self._enabled,
                    "sync_type": self._sync_type,
                    "notify": self._notify,
                    "del_source": self._del_source,
                    "del_history": False,
                    "exclude_path": self._exclude_path,
                    "library_path": self._library_path
                })

    @staticmethod
    def get_command() -> List[Dict[str, Any]]:
        """
        定义远程控制命令
        :return: 命令关键字、事件、描述、附带数据
        """
        pass

    def get_api(self) -> List[Dict[str, Any]]:
        return [
            {
                "path": "/delete_history",
                "endpoint": self.delete_history,
                "methods": ["GET"],
                "summary": "删除订阅历史记录"
            }
        ]

    def delete_history(self, key: str, apikey: str):
        """
        删除历史记录
        """
        if apikey != settings.API_TOKEN:
            return schemas.Response(success=False, message="API密钥错误")
        # 历史记录
        historys = self.get_data('history')
        if not historys:
            return schemas.Response(success=False, message="未找到历史记录")
        # 删除指定记录
        historys = [h for h in historys if h.get("unique") != key]
        self.save_data('history', historys)
        return schemas.Response(success=True, message="删除成功")

    def get_service(self) -> List[Dict[str, Any]]:
        """
        注册插件公共服务
        [{
            "id": "服务ID",
            "name": "服务名称",
            "trigger": "触发器：cron/interval/date/CronTrigger.from_crontab()",
            "func": self.xxx,
            "kwargs": {} # 定时器参数
        }]
        """
        return []

    def get_form(self) -> Tuple[List[dict], Dict[str, Any]]:
        """
        拼装插件配置页面，需要返回两块数据：1、页面配置；2、数据结构
        """
        return [
            {
                'component': 'VForm',
                'content': [
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 3
                                },
                                'content': [
                                    {
                                        'component': 'VSwitch',
                                        'props': {
                                            'model': 'enabled',
                                            'label': '启用插件',
                                        }
                                    }
                                ]
                            },
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 3
                                },
                                'content': [
                                    {
                                        'component': 'VSwitch',
                                        'props': {
                                            'model': 'notify',
                                            'label': '发送通知',
                                        }
                                    }
                                ]
                            },
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 3
                                },
                                'content': [
                                    {
                                        'component': 'VSwitch',
                                        'props': {
                                            'model': 'del_source',
                                            'label': '删除源文件',
                                        }
                                    }
                                ]
                            },
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 3
                                },
                                'content': [
                                    {
                                        'component': 'VSwitch',
                                        'props': {
                                            'model': 'del_history',
                                            'label': '删除历史',
                                        }
                                    }
                                ]
                            }
                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 4
                                },
                                'content': [
                                    {
                                        'component': 'VSelect',
                                        'props': {
                                            'model': 'sync_type',
                                            'label': '媒体库同步方式',
                                            'items': [
                                                {'title': 'Webhook', 'value': 'webhook'},
                                                {'title': 'Scripter X', 'value': 'plugin'}
                                            ]
                                        }
                                    }
                                ]
                            },
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                    'md': 8
                                },
                                'content': [
                                    {
                                        'component': 'VTextField',
                                        'props': {
                                            'model': 'exclude_path',
                                            'label': '排除路径'
                                        }
                                    }
                                ]
                            }
                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                },
                                'content': [
                                    {
                                        'component': 'VTextarea',
                                        'props': {
                                            'model': 'library_path',
                                            'rows': '2',
                                            'label': '媒体库路径映射',
                                            'placeholder': '媒体服务器路径:MoviePilot路径（一行一个）'
                                        }
                                    }
                                ]
                            }
                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                },
                                'content': [
                                    {
                                        'component': 'VAlert',
                                        'props': {
                                            'type': 'info',
                                            'variant': 'tonal',
                                            'text': '媒体库同步方式分为Webhook、Scripter X：'
                                                    '1、Webhook需要Emby4.8.0.45及以上开启媒体删除的Webhook。'
                                                    '2、Scripter X方式需要emby安装并配置Scripter X插件，无需配置执行周期。'
                                                    '3、启用该插件后，非媒体服务器触发的源文件删除，也会同步处理下载器中的下载任务。'
                                        }
                                    }
                                ]
                            }
                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                },
                                'content': [
                                    {
                                        'component': 'VAlert',
                                        'props': {
                                            'type': 'info',
                                            'variant': 'tonal',
                                            'text': '关于路径映射（转移后文件路径）：'
                                                    'emby:/data/A.mp4,'
                                                    'moviepilot:/mnt/link/A.mp4。'
                                                    '路径映射填/data:/mnt/link。'
                                                    '路径一样可不填；不同库应分别配置映射。'
                                                    '电影和单集支持映射后同路径同文件名的STRM后缀差异。'
                                                    '无法确认版本路径时跳过删除，避免误删其他版本。'
                                        }
                                    }
                                ]
                            }
                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                },
                                'content': [
                                    {
                                        'component': 'VAlert',
                                        'props': {
                                            'type': 'info',
                                            'variant': 'tonal',
                                            'text': '排除路径：命中排除路径后请求云盘删除插件删除云盘资源。'
                                        }
                                    }
                                ]
                            }
                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                },
                                'content': [
                                    {
                                        'component': 'VAlert',
                                        'props': {
                                            'type': 'info',
                                            'variant': 'tonal',
                                            'text': 'Scripter X配置文档：'
                                                    'https://github.com/thsrite/'
                                                    'MediaSyncDel/blob/main/MoviePilot/MoviePilot.md'
                                        }
                                    }
                                ]
                            }
                        ]
                    },
                    {
                        'component': 'VRow',
                        'content': [
                            {
                                'component': 'VCol',
                                'props': {
                                    'cols': 12,
                                },
                                'content': [
                                    {
                                        'component': 'VAlert',
                                        'props': {
                                            'type': 'info',
                                            'variant': 'tonal',
                                            'text': '路径映射配置文档：'
                                                    'https://github.com/thsrite/MediaSyncDel/blob/main/path.md'
                                        }
                                    }
                                ]
                            }
                        ]
                    }
                ]
            }
        ], {
            "enabled": False,
            "notify": True,
            "del_source": False,
            "del_history": False,
            "library_path": "",
            "sync_type": "webhook",
            "exclude_path": "",
        }

    def get_page(self) -> List[dict]:
        """
        拼装插件详情页面，需要返回页面配置，同时附带数据
        """
        # 查询同步详情
        historys = self.get_data('history')
        if not historys:
            return [
                {
                    'component': 'div',
                    'text': '暂无数据',
                    'props': {
                        'class': 'text-center',
                    }
                }
            ]
        # 数据按时间降序排序
        historys = sorted(historys, key=lambda x: x.get('del_time'), reverse=True)
        # 拼装页面
        contents = []
        for history in historys:
            htype = history.get("type")
            title = history.get("title")
            unique = history.get("unique")
            year = history.get("year")
            season = history.get("season")
            episode = history.get("episode")
            image = history.get("image")
            del_time = history.get("del_time")

            if season:
                sub_contents = [
                    {
                        'component': 'VCardText',
                        'props': {
                            'class': 'pa-0 px-2'
                        },
                        'text': f'类型：{htype}'
                    },
                    {
                        'component': 'VCardText',
                        'props': {
                            'class': 'pa-0 px-2'
                        },
                        'text': f'标题：{title}'
                    },
                    {
                        'component': 'VCardText',
                        'props': {
                            'class': 'pa-0 px-2'
                        },
                        'text': f'年份：{year}'
                    },
                    {
                        'component': 'VCardText',
                        'props': {
                            'class': 'pa-0 px-2'
                        },
                        'text': f'季：{season}'
                    },
                    {
                        'component': 'VCardText',
                        'props': {
                            'class': 'pa-0 px-2'
                        },
                        'text': f'集：{episode}'
                    },
                    {
                        'component': 'VCardText',
                        'props': {
                            'class': 'pa-0 px-2'
                        },
                        'text': f'时间：{del_time}'
                    }
                ]
            else:
                sub_contents = [
                    {
                        'component': 'VCardText',
                        'props': {
                            'class': 'pa-0 px-2'
                        },
                        'text': f'类型：{htype}'
                    },
                    {
                        'component': 'VCardText',
                        'props': {
                            'class': 'pa-0 px-2'
                        },
                        'text': f'标题：{title}'
                    },
                    {
                        'component': 'VCardText',
                        'props': {
                            'class': 'pa-0 px-2'
                        },
                        'text': f'年份：{year}'
                    },
                    {
                        'component': 'VCardText',
                        'props': {
                            'class': 'pa-0 px-2'
                        },
                        'text': f'时间：{del_time}'
                    }
                ]

            contents.append(
                {
                    'component': 'VCard',
                    'content': [
                        {
                            "component": "VDialogCloseBtn",
                            "props": {
                                'innerClass': 'absolute top-0 right-0',
                            },
                            'events': {
                                'click': {
                                    'api': 'plugin/MediaSyncDelStrm/delete_history',
                                    'method': 'get',
                                    'params': {
                                        'key': unique,
                                        'apikey': settings.API_TOKEN
                                    }
                                }
                            },
                        },
                        {
                            'component': 'div',
                            'props': {
                                'class': 'd-flex justify-space-start flex-nowrap flex-row',
                            },
                            'content': [
                                {
                                    'component': 'div',
                                    'content': [
                                        {
                                            'component': 'VImg',
                                            'props': {
                                                'src': image,
                                                'height': 120,
                                                'width': 80,
                                                'aspect-ratio': '2/3',
                                                'class': 'object-cover shadow ring-gray-500',
                                                'cover': True
                                            }
                                        }
                                    ]
                                },
                                {
                                    'component': 'div',
                                    'content': sub_contents
                                }
                            ]
                        }
                    ]
                }
            )

        return [
            {
                'component': 'div',
                'props': {
                    'class': 'grid gap-3 grid-info-card',
                },
                'content': contents
            }
        ]

    @eventmanager.register(EventType.WebhookMessage)
    def sync_del_by_webhook(self, event: Event):
        """
        emby删除媒体库同步删除历史记录
        webhook
        """
        if not self._enabled or str(self._sync_type) != "webhook":
            return

        event_data: schemas.WebhookEventInfo = event.event_data
        event_type = event_data.event

        # Emby Webhook event_type = library.deleted
        if not event_type or str(event_type) not in ['library.deleted', 'ItemDeleted']:
            return

        # 媒体类型
        item = (event_data.json_object or {}).get("Item") or {}
        media_type = item.get("Type") or event_data.media_type or event_data.item_type
        # 媒体名称
        media_name = event_data.item_name
        # 媒体路径
        media_path = event_data.item_path
        # 兼容windows路径 如 C:\test.mp4 转换为 C:/test.mp4
        media_path = (media_path or "").replace('\\', '/')
        if not media_path or not media_name:
            return
        # tmdb_id
        tmdb_id = self.__tmdb_from_event(event_data)
        if getattr(event_data, "media_source", None) is not None and not tmdb_id:
            logger.warning("Non-TMDB or invalid webhook identity; skipped")
            return
        # 季数
        season_num = event_data.season_id
        # 集数
        episode_num = event_data.episode_id
        # 操作时间戳
        # Raw Emby Season IndexNumber means season number, not episode number.
        if media_type == "Season":
            season_num = item.get("IndexNumber")
            if season_num is None:
                season_num = event_data.season_id
            if season_num is None:
                season_num = event_data.episode_id
            episode_num = None
        elif media_type == "Series":
            season_num = episode_num = None
        elif str(media_type).lower() in {"tv", "tvshow"} and (season_num is None or episode_num is None):
            logger.warning("Ambiguous TV webhook deletion scope; skipped")
            return
        delete_time = self.format_timestamp(event_data.json_object or {})

        """
        执行删除逻辑
        """
        if self._exclude_path and media_path and any(
                os.path.abspath(media_path).startswith(os.path.abspath(path)) for path in
                self._exclude_path.split(",")):
            logger.info(f"媒体路径 {media_path} 已被排除，暂不处理")
            # 发送消息通知网盘删除插件删除网盘资源
            self.eventmanager.send_event(EventType.PluginAction,
                                         {
                                             "action": "networkdisk_del",
                                             "media_path": media_path,
                                             "media_name": media_name,
                                             "tmdb_id": tmdb_id,
                                             "media_type": media_type,
                                             "season_num": season_num,
                                             "episode_num": episode_num,
                                         })
            return

        # 兼容emby webhook season删除没有发送tmdbid
        if not tmdb_id and str(media_type) != 'Season':
            logger.error(f"{media_name} 同步删除失败，未获取到TMDB ID，请检查媒体库媒体是否刮削")
            return

        self.__sync_del(media_type=media_type,
                        media_name=media_name,
                        media_path=media_path,
                        tmdb_id=tmdb_id,
                        season_num=season_num,
                        episode_num=episode_num,
                        delete_time=delete_time)

    @eventmanager.register(EventType.WebhookMessage)
    def sync_del_by_plugin(self, event: Event):
        """
        emby删除媒体库同步删除历史记录
        Scripter X插件
        """
        if not self._enabled or str(self._sync_type) != "plugin":
            return

        event_data: schemas.WebhookEventInfo = event.event_data
        event_type = event_data.event

        # Scripter X插件 event_type = media_del
        if not event_type or str(event_type) != 'media_del':
            return

        # Scripter X插件 需要是否虚拟标识
        item_isvirtual = event_data.item_isvirtual
        if item_isvirtual is None or str(item_isvirtual).strip().lower() not in {"true", "false"}:
            logger.error("Scripter X插件方式，item_isvirtual参数未配置，为防止误删除，暂停插件运行")
            self.update_config({
                "enabled": False,
                "del_source": self._del_source,
                "exclude_path": self._exclude_path,
                "library_path": self._library_path,
                "notify": self._notify,
                "sync_type": self._sync_type,
            })
            return

        # 如果是虚拟item，则直接return，不进行删除
        if str(item_isvirtual).strip().lower() == "true":
            return

        # 媒体类型
        media_type = event_data.item_type
        # 媒体名称
        media_name = event_data.item_name
        # 媒体路径
        media_path = event_data.item_path
        # 兼容windows路径 如 C:\test.mp4 转换为 C:/test.mp4
        media_path = (media_path or "").replace('\\', '/')
        if not media_path or not media_name:
            return
        # tmdb_id
        tmdb_id = self.__tmdb_from_event(event_data)
        if getattr(event_data, "media_source", None) is not None and not tmdb_id:
            logger.warning("Non-TMDB or invalid webhook identity; skipped")
            return
        # 季数
        season_num = event_data.season_id
        # 集数
        episode_num = event_data.episode_id

        """
        执行删除逻辑
        """
        if self._exclude_path and media_path and any(
                os.path.abspath(media_path).startswith(os.path.abspath(path)) for path in
                self._exclude_path.split(",")):
            logger.info(f"媒体路径 {media_path} 已被排除，暂不处理")
            # 发送消息通知网盘删除插件删除网盘资源
            self.eventmanager.send_event(EventType.PluginAction,
                                         {
                                             "action": "networkdisk_del",
                                             "media_path": media_path,
                                             "media_name": media_name,
                                             "tmdb_id": tmdb_id,
                                             "media_type": media_type,
                                             "season_num": season_num,
                                             "episode_num": episode_num,
                                         })
            return

        if not tmdb_id or not str(tmdb_id).isdigit():
            logger.error(f"{media_name} 同步删除失败，未获取到TMDB ID，请检查媒体库媒体是否刮削")
            return

        self.__sync_del(media_type=media_type,
                        media_name=media_name,
                        media_path=media_path,
                        tmdb_id=tmdb_id,
                        season_num=season_num,
                        episode_num=episode_num)

    @eventmanager.register(EventType.PluginAction)
    def sync_del(self, event: Event = None):
        """
        扫描
        """
        if not self._enabled or not event:
            return

        event_data = event.event_data
        if not event_data or event_data.get("action") != "media_sync_del":
            return

        logger.info(f"收到媒体同步删除请求：{event_data}")
        # 媒体类型
        media_type = event_data.get("media_type")
        # 媒体名称
        media_name = event_data.get("media_name")
        # 媒体路径
        media_path = event_data.get("media_path")
        # tmdb_id
        source = event_data.get("media_source")
        identity = event_data.get("media_id")
        if source is not None or identity is not None:
            if getattr(source, "value", source) != MediaSource.TMDB.value:
                return
            tmdb_id = identity
        else:
            tmdb_id = event_data.get("tmdb_id")
        # 季数
        season_num = event_data.get("season_num")
        # 集数
        episode_num = event_data.get("episode_num")

        self.__sync_del(media_type=media_type,
                        media_name=media_name,
                        media_path=media_path,
                        tmdb_id=tmdb_id,
                        season_num=season_num,
                        episode_num=episode_num)

    def __sync_del(
        self,
        media_type: str,
        media_name: str,
        media_path: str,
        tmdb_id: int,
        season_num: str,
        episode_num: str,
        delete_time: Optional[str] = None,
    ):
        if not media_type or not media_name or not media_path:
            logger.error(f"{media_name} 同步删除失败，未获取到媒体类型，请检查媒体是否刮削")
            return

        # 先按完整目录边界应用一次最长路径映射，再校验删除范围。
        media_path = self.__map_media_path(media_path)
        if not self.__usable_target(media_path):
            logger.warning(f"{media_name} 删除路径无效或映射不明确，跳过同步删除")
            return

        # 整剧/整季事件的目录可能仍有其他版本，不能仅凭目录存在就退出。
        # 必须先确认本地目录可读，再逐条确认整理目标已删除。
        group = self.__is_group_scope(media_type, episode_num)
        anchor, scope_state = self.__deletion_anchor(media_path, group)
        if not anchor or (not group and scope_state != "missing"):
            logger.warning(f"删除路径 {media_path} 仍存在或无法可靠访问，跳过同步删除；请检查挂载和路径映射")
            return
        if group and scope_state == "directory":
            logger.info(f"删除目录 {media_path} 仍存在，进入逐文件核验模式（保留其他版本）")

        # 查询转移记录
        msg, transfer_history = self.__get_transfer_his(media_type=media_type,
                                                        media_name=media_name,
                                                        media_path=media_path,
                                                        tmdb_id=tmdb_id,
                                                        season_num=season_num,
                                                        episode_num=episode_num)

        if not transfer_history:
            logger.warn(
                f"{media_type} {media_name} 未获取到可删除数据，请检查路径映射是否配置错误，请检查tmdbid获取是否正确")
            return

        # 若目录仍在而所有候选均不可见（例如断开的挂载暴露出空目录），
        # 单凭一个目录事件无法区分真实删除与存储异常。至少找到一个仍可见的
        # 对应媒体文件作为当前目录视图的旁证；完整消失的目录走独立校验。
        witness = None
        if group and scope_state == "directory":
            witness = self.__find_live_witness(transfer_history, media_path, anchor)
            if not witness:
                logger.warning(f"目录 {media_path} 仍在但无可确认的存留媒体，无法区分全部删除与路径/挂载异常，保留整理记录")
                return

        logger.info(f"开始同步删除 {msg}, 获取到 {len(transfer_history)} 条转移记录")
        # 开始删除
        year = None
        del_torrent_hashs = []
        stop_torrent_hashs = []
        error_cnt = 0
        image = 'https://emby.media/notificationicon.png'
        deleted_count = 0
        # 同一目录内同名且后缀不同的 STRM/视频，或映射后路径相同的多条
        # 历史，无法从整组事件区分版本。保留不明确的路径，不猜测分辨率。
        ambiguous = self.__ambiguous_paths(transfer_history)
        # 整组目录仍在时，若可见媒体的文件名根本不在候选记录里，说明
        # 可能有改名或不同 STRM 布局。缺失记录不能仅凭路径推断为已删。
        known_stems = {self.__stem_key(r.dest).casefold() for r in transfer_history if r.dest}
        for transferhis in transfer_history:
            title = transferhis.title
            if not title or title not in media_name:
                logger.warn(
                    f"当前转移记录 {transferhis.id} {title} {transferhis.media_source}:{transferhis.media_id} 与删除媒体{media_name}不符，防误删，暂不自动删除")
                continue
            # 所有删除入口均在数据库删除之前进行最终路径校验，
            # 与是否开启删除源文件无关。查询结果只是候选记录。
            if not self.__eligible(transferhis) or not self.__path_matches_scope(
                    transferhis.dest, media_path, media_type, episode_num):
                logger.warning(f"记录 {transferhis.id} 不在确认的删除范围内，跳过")
                continue
            # 时间保护逐条判断，较新的保留版本不应阻断其他已删除版本。
            if delete_time and (not transferhis.date or delete_time < transferhis.date):
                logger.info(f"记录 {transferhis.id} 整理时间晚于删除事件或时间未知，保留")
                continue
            if self.__normalized_path(transferhis.dest) in ambiguous:
                logger.warning(f"记录 {transferhis.id} 存在同路径或 STRM 同名歧义，保留")
                continue
            # 在真正删除记录前重新读取数据库、重新检查当前文件状态；
            # 不把查询时的候选或早先的不存在结果当成删除凭证。
            current = self._transferhis.get(transferhis.id)
            if not current or not self.__same_record(transferhis, current):
                logger.info(f"记录 {transferhis.id} 已变化或不存在，跳过")
                continue
            current_anchor, current_scope = self.__deletion_anchor(media_path, group)
            if (not current_anchor or current_scope != scope_state or
                    (witness and self.__entry_state(witness, current_anchor) != "present") or
                    not self.__record_missing(current, media_path, current_anchor, group, known_stems)):
                logger.info(f"记录 {transferhis.id} 目标文件仍存在或删除状态不明确，保留：{transferhis.dest}")
                continue
            image = current.image or image
            year = current.year

            # 0、只删除已通过逐文件核验的整理记录
            self._transferhis.delete(transferhis.id)
            if self._transferhis.get(transferhis.id) is not None:
                logger.warning(f"V3 did not delete transfer history {transferhis.id}; skip related file operations")
                continue
            deleted_count += 1

            # 删除种子任务
            if self._del_source:
                # 部分整剧/整季删除仅清理历史，源文件或种子可能仍被同目录的
                # 其他版本共享。目录完整删除且仍可核验时才沿用原源文件逻辑。
                if group and (scope_state != "missing" or current_scope != "missing"):
                    logger.info(f"记录 {transferhis.id} 属于同目录部分删除，仅清理整理历史，保留源文件和下载任务")
                    continue
                target = self.__normalized_path(media_path)
                dest = self.__normalized_path(transferhis.dest)
                group = self.__is_group_scope(media_type, episode_num)
                if not dest or not (self.__is_descendant(dest, target) if group else dest == target):
                    logger.warning(f"History deleted but source file kept: path not verified for record {transferhis.id}")
                    continue
                if getattr(transferhis, "src_storage", "local") != "local" or getattr(transferhis, "dest_storage", "local") != "local":
                    logger.warning(f"History deleted but non-local storage kept: record {transferhis.id}")
                    continue
                # 1、直接删除源文件
                if transferhis.src and Path(transferhis.src).suffix in settings.RMT_MEDIAEXT:
                    # 若目标重新出现或挂载状态变化，不主动删除目标或源文件。
                    # Emby 删除事件只授权清理已经消失的目标，不能删除新整理文件。
                    final_anchor, final_scope = self.__deletion_anchor(media_path, group)
                    if (not final_anchor or final_scope != "missing" or
                            not self.__record_missing(current, media_path, final_anchor, group, known_stems)):
                        logger.warning(f"记录 {transferhis.id} 删除状态已变化，保留源文件和下载任务")
                        continue
                    if Path(transferhis.src).exists():
                        logger.info(f"源文件 {transferhis.src} 开始删除")
                        Path(transferhis.src).unlink(missing_ok=True)
                        logger.info(f"源文件 {transferhis.src} 已删除")
                        self.__remove_parent_dir(Path(transferhis.src))

                    if transferhis.download_hash:
                        try:
                            # 2、判断种子是否被删除完
                            delete_flag, success_flag, handle_torrent_hashs = self.handle_torrent(
                                type=transferhis.type,
                                src=transferhis.src,
                                torrent_hash=transferhis.download_hash)
                            if not success_flag:
                                error_cnt += 1
                            else:
                                if delete_flag:
                                    del_torrent_hashs += handle_torrent_hashs
                                else:
                                    stop_torrent_hashs += handle_torrent_hashs
                        except Exception as e:
                            logger.error("删除种子失败：%s" % str(e))

        if not deleted_count:
            return
        logger.info(f"同步删除 {msg} 完成！ 删除记录 {deleted_count} 条")

        media_type = MediaType.MOVIE if str(media_type).lower() in {"movie", "mov"} else MediaType.TV

        # 发送消息
        if self._notify:
            backrop_image = self.__safe_image(
                mediaid=tmdb_id,
                mtype=media_type,
                image_type=MediaImageType.Backdrop,
                season=season_num,
                episode=episode_num
            ) or image

            torrent_cnt_msg = ""
            if del_torrent_hashs:
                torrent_cnt_msg += f"删除种子{len(set(del_torrent_hashs))}个\n"
            if stop_torrent_hashs:
                stop_cnt = 0
                # 排除已删除
                for stop_hash in set(stop_torrent_hashs):
                    if stop_hash not in set(del_torrent_hashs):
                        stop_cnt += 1
                if stop_cnt > 0:
                    torrent_cnt_msg += f"暂停种子{stop_cnt}个\n"
            if error_cnt:
                torrent_cnt_msg += f"删种失败{error_cnt}个\n"
            # 发送通知
            try:
                self.post_message(
                    mtype=MessageType.Plugin,
                    title="媒体库同步删除任务完成",
                    image=backrop_image,
                    text=f"{msg}\n"
                         f"删除记录{deleted_count}个\n"
                         f"{torrent_cnt_msg}"
                         f"时间 {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(time.time()))}"
                )
            except Exception as exc:
                logger.warning(f"Sync deletion notification failed: {exc}")

        # 读取历史记录
        history = self.get_data('history') or []

        # 获取poster
        poster_image = self.__safe_image(
            mediaid=tmdb_id,
            mtype=media_type,
            image_type=MediaImageType.Poster,
        ) or image
        history.append({
            "type": media_type.value,
            "title": media_name,
            "year": year,
            "path": media_path,
            "season": season_num if season_num and str(season_num).isdigit() else None,
            "episode": episode_num if episode_num and str(episode_num).isdigit() else None,
            "image": poster_image,
            "del_time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time())),
            "unique": f"{media_name}:{tmdb_id}:{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(time.time()))}"
        })

        # 保存历史
        self.save_data("history", history)

    def __safe_image(self, **kwargs):
        if not kwargs.get("mediaid"):
            return None
        try:
            for key in ("season", "episode"):
                value = kwargs.get(key)
                if value is not None:
                    kwargs[key] = int(value) if str(value).isdigit() else None
            return self.chain.obtain_specific_image(**kwargs)
        except Exception as exc:
            logger.warning(f"Optional image lookup failed: {exc}")
            return None

    def __remove_parent_dir(self, file_path: Path):
        """
        删除父目录
        """
        # 删除空目录
        # 判断当前媒体父路径下是否有媒体文件，如有则无需遍历父级
        if not SystemUtils.exits_files(file_path.parent, settings.RMT_MEDIAEXT):
            # 判断父目录是否为空, 为空则删除
            i = 0
            for parent_path in file_path.parents:
                i += 1
                if i > 3:
                    break
                if str(parent_path.parent) != str(file_path.root):
                    # 父目录非根目录，才删除父目录
                    if not SystemUtils.exits_files(parent_path, settings.RMT_MEDIAEXT):
                        # 当前路径下没有媒体文件则删除
                        try:
                            parent_path.rmdir()
                        except OSError:
                            break
                        logger.warn(f"本地空目录 {parent_path} 已删除")

    @staticmethod
    def __tmdb_from_event(event_data):
        source = getattr(event_data, "media_source", None)
        identity = getattr(event_data, "media_id", None)
        if source is not None or identity is not None:
            if getattr(source, "value", source) != MediaSource.TMDB.value:
                return None
            value = identity
        else:
            value = getattr(event_data, "tmdb_id", None)
        value = str(value or "").strip()
        return str(int(value)) if value.isascii() and value.isdigit() and int(value) > 0 else None

    @staticmethod
    def __number(value):
        if value is None or value == "":
            return None
        value = str(value).strip()
        if not value.isascii() or not value.isdigit():
            raise ValueError("invalid season or episode number")
        return str(int(value)).zfill(2)

    @staticmethod
    def __normalized_path(value):
        # Normalize both Emby Windows paths and MoviePilot POSIX paths, without
        # resolving the filesystem (the deleted path may no longer exist).
        if value is None:
            return ""
        path = str(value).replace("\\", "/")
        if not path or "\x00" in path or not path.strip() or ".." in path.split("/"):
            return ""
        if re.match(r"^[A-Za-z]:/", path):
            return path[0].upper() + ":" + posixpath.normpath(path[2:])
        if not path.startswith("/"):
            return ""
        # Do not confuse UNC shares with local POSIX paths.
        if path.startswith("//") and not path.startswith("///"):
            if len([part for part in path[2:].split("/") if part and part != "."]) < 2:
                return ""
        return posixpath.normpath(path)

    @classmethod
    def __usable_target(cls, value):
        path = cls.__normalized_path(value)
        if not path or path == "/" or re.fullmatch(r"[A-Z]:/", path):
            return False
        if path.startswith("//") and len(path[2:].split("/")) <= 2:
            return False
        return True

    @classmethod
    def __is_descendant(cls, value, parent):
        path = cls.__normalized_path(value)
        root = cls.__normalized_path(parent)
        return bool(path and root and path != root and path.startswith(root.rstrip("/") + "/"))

    def __map_media_path(self, value):
        path = self.__normalized_path(value)
        if not self.__usable_target(path):
            return ""
        if not self._library_path:
            return path
        matches = []
        for line in self._library_path.splitlines():
            if not line.strip():
                continue
            # Retain existing source:destination syntax, including drive letters.
            match = re.fullmatch(r"((?:[A-Za-z]:)?[^:]+):((?:[A-Za-z]:)?[^:]+)", line.strip())
            if not match:
                logger.warning(f"无效媒体库路径映射：{line!r}")
                return ""
            source = self.__normalized_path(match.group(1).strip())
            destination = self.__normalized_path(match.group(2).strip())
            if not source or not destination:
                logger.warning(f"无效媒体库路径映射：{line!r}")
                return ""
            if path == source or self.__is_descendant(path, source):
                suffix = path[len(source.rstrip("/")):].lstrip("/")
                target = self.__normalized_path(destination.rstrip("/") + "/" + suffix)
                matches.append((len(source), target))
        if not matches:
            return path
        longest = max(length for length, _ in matches)
        targets = {target for length, target in matches if length == longest}
        if len(targets) != 1:
            logger.warning(f"媒体路径 {path} 命中冲突映射，跳过同步删除")
            return ""
        target = targets.pop()
        logger.info(f"媒体库路径映射：{path} -> {target}")
        return target

    @staticmethod
    def __eligible(row):
        # Never remove failure receipts owned by the V3 transfer task state machine.
        return getattr(row, "status", True) is True and not getattr(row, "transfer_task_id", None)

    @staticmethod
    def __is_group_scope(media_type, episode_num):
        kind = str(getattr(media_type, "value", media_type)).strip().lower()
        return kind in {"series", "season", "tv", "tvshow"} and episode_num in (None, "")

    @classmethod
    def __same_strm_stem(cls, dest, target):
        dest = cls.__normalized_path(dest)
        target = cls.__normalized_path(target)
        if not dest or not target or dest == target:
            return False
        # Full path (including the library/version directory) must agree; only
        # the final extension may differ, and one side must be a STRM file.
        a, a_ext = posixpath.splitext(dest)
        b, b_ext = posixpath.splitext(target)
        return bool(a_ext and b_ext and a == b and
                    (a_ext.lower() == ".strm" or b_ext.lower() == ".strm"))

    @classmethod
    def __path_matches_scope(cls, dest, target, media_type, episode_num):
        dest = cls.__normalized_path(dest)
        target = cls.__normalized_path(target)
        if not dest or not cls.__usable_target(target):
            return False
        if cls.__is_group_scope(media_type, episode_num):
            return cls.__is_descendant(dest, target)
        return dest == target or cls.__same_strm_stem(dest, target)

    def __select_version(self, rows, media_path):
        # Exact path first; then STRM extension-only compatibility. Never
        # fall back to identity alone, even when only one candidate exists.
        target = self.__normalized_path(media_path)
        if not self.__usable_target(target):
            return []
        exact = [r for r in rows if self.__normalized_path(r.dest) == target]
        if exact:
            if any(self.__same_strm_stem(r.dest, target) for r in rows):
                logger.warning(f"删除路径 {target} 存在同名 STRM/视频整理记录，保留不明确版本")
                return []
            return exact
        same_stem = [r for r in rows if self.__same_strm_stem(r.dest, target)]
        distinct = {self.__normalized_path(r.dest) for r in same_stem}
        if len(distinct) == 1:
            return same_stem
        if rows:
            logger.warning(f"删除路径 {target} 无法唯一确认版本，跳过整理记录删除")
        return []

    def __select_directory(self, rows, media_path):
        target = self.__normalized_path(media_path)
        if not self.__usable_target(target):
            return []
        selected = [r for r in rows if self.__is_descendant(r.dest, target)]
        if len(selected) != len(rows):
            logger.info(f"目录范围过滤：{target}，保留其他路径的 {len(rows) - len(selected)} 条候选记录")
        if rows and not selected:
            logger.warning(f"删除目录 {target} 未匹配到整理记录，请检查媒体库路径映射")
        return selected

    @classmethod
    def __local_path(cls, value):
        """Filesystem verification is restricted to native local absolute POSIX paths."""
        path = cls.__normalized_path(value)
        if not cls.__usable_target(path) or not path.startswith("/") or path.startswith("//"):
            return ""
        return path

    @staticmethod
    def __directory_entries(path):
        """Return a fresh directory listing, or None on any ambiguity or I/O error.

        Do not follow directory symlinks: a broken/remapped link is not deletion
        evidence. File symlinks, including dangling ones, count as present.
        """
        try:
            for part in reversed(Path(path).parents):
                if not stat.S_ISDIR(os.lstat(part).st_mode):
                    return None
            if not stat.S_ISDIR(os.lstat(path).st_mode):
                return None
            with os.scandir(path) as entries:
                return {entry.name for entry in entries}
        except (OSError, ValueError):
            return None

    @classmethod
    def __entry_state(cls, path, anchor):
        """Return present/directory/missing/unknown within a readable local anchor.

        An absent name in a readable directory must also produce ENOENT from
        lstat. Permission, stale mounts, invalid paths and symlinks in ancestor
        directories are not evidence of absence.
        """
        path, anchor = cls.__local_path(path), cls.__local_path(anchor)
        if not path or not anchor or not (path == anchor or cls.__is_descendant(path, anchor)):
            return "unknown"
        entries = cls.__directory_entries(anchor)
        if entries is None:
            return "unknown"
        if path == anchor:
            return "directory"
        parent = anchor
        parts = path[len(anchor.rstrip("/")):].lstrip("/").split("/")
        for i, name in enumerate(parts):
            child = posixpath.join(parent, name)
            last = i == len(parts) - 1
            try:
                info = os.lstat(child)
            except FileNotFoundError:
                # A case-insensitive collision or inconsistent listing is unsafe.
                if any(entry.casefold() == name.casefold() for entry in entries):
                    return "unknown"
                return "missing"
            except (OSError, ValueError):
                return "unknown"
            if name not in entries:
                return "unknown"
            if last:
                if stat.S_ISDIR(info.st_mode):
                    return "directory" if cls.__directory_entries(child) is not None else "unknown"
                return "present"
            if not stat.S_ISDIR(info.st_mode):
                return "unknown"
            entries = cls.__directory_entries(child)
            if entries is None:
                return "unknown"
            parent = child
        return "unknown"

    def __deletion_anchor(self, target, group):
        """Check the event's local scope with conservative accessibility checks.

        A readable parent is required; if an individual file's enclosing movie
        directory was removed, allow one additional parent, not an arbitrary
        walk to /. For a group event, do not infer deletion if its parent is
        missing/inaccessible. A vanished directory under a readable parent is
        accepted only in the current filesystem view.
        """
        target = self.__local_path(target)
        if not target:
            return "", "unknown"
        # The destination of any matching explicit mapping must be visible.
        # This rejects a missing mapped library root rather than walking above it.
        if self._library_path:
            for line in self._library_path.splitlines():
                if not line.strip():
                    continue
                match = re.fullmatch(r"((?:[A-Za-z]:)?[^:]+):((?:[A-Za-z]:)?[^:]+)", line.strip())
                if not match:
                    return "", "unknown"
                dest = self.__normalized_path(match.group(2).strip())
                if target == dest or self.__is_descendant(target, dest):
                    if target == dest or self.__directory_entries(dest) is None:
                        return "", "unknown"
        parent = posixpath.dirname(target)
        if not self.__local_path(parent):
            return "", "unknown"
        if self.__directory_entries(parent) is None:
            if group:
                return "", "unknown"
            grandparent = posixpath.dirname(parent)
            if (not self.__local_path(grandparent) or
                    self.__entry_state(parent, grandparent) != "missing"):
                return "", "unknown"
            parent = grandparent
        state = self.__entry_state(target, parent)
        if group:
            if state == "directory":
                return target, state
            if state == "missing":
                return parent, state
            return "", "unknown"
        return (parent, state) if state == "missing" else ("", state)

    @classmethod
    def __stem_key(cls, value):
        path = cls.__normalized_path(value)
        # Keep directory boundaries and case; case-fold only when testing for
        # ambiguous existing entries, not when selecting a version.
        return posixpath.splitext(path)[0] if path else ""

    @classmethod
    def __ambiguous_paths(cls, rows):
        from collections import Counter
        paths = [cls.__normalized_path(row.dest) for row in rows]
        counts = Counter(path for path in paths if path)
        groups = {}
        for path in counts:
            groups.setdefault(cls.__stem_key(path).casefold(), set()).add(path)
        ambiguous = {path for path, count in counts.items() if count > 1}
        for group in groups.values():
            if len(group) > 1 and any(posixpath.splitext(p)[1].lower() == ".strm" for p in group):
                ambiguous.update(group)
        return ambiguous

    @staticmethod
    def __same_record(old, new):
        # IDs alone are not sufficient if a concurrent reorganization updated
        # the row. This is a final best-effort check, not a database lock.
        fields = ("id", "dest", "src", "date", "status", "transfer_task_id", "media_source",
                  "media_id", "type", "seasons", "episodes", "dest_storage", "src_storage", "download_hash")
        return all(getattr(old, key, None) == getattr(new, key, None) for key in fields)

    @staticmethod
    def __media_extensions():
        extensions = {".strm", ".mkv", ".mp4", ".avi", ".mov", ".ts", ".m2ts", ".wmv", ".flv", ".webm", ".iso", ".rmvb", ".mpg", ".mpeg", ".m4v"}
        configured = getattr(settings, "RMT_MEDIAEXT", []) or []
        if isinstance(configured, str):
            configured = re.split(r"[,;\s]+", configured)
        extensions.update("." + str(ext).lower().lstrip(".") for ext in configured if ext)
        return extensions

    def __find_live_witness(self, rows, target, anchor):
        """Find a still-visible local history file (or its same-stem STRM peer).

        The witness must remain visible before each deletion; an empty folder
        alone is not proof of a healthy storage view.
        """
        media_ext = self.__media_extensions()
        for row in rows:
            storage = getattr(row, "dest_storage", None)
            if (getattr(storage, "value", storage) or "local") != "local":
                continue
            dest = self.__local_path(row.dest)
            if not dest or not self.__is_descendant(dest, target):
                continue
            parent = posixpath.dirname(dest)
            if self.__entry_state(parent, anchor) != "directory":
                continue
            entries = self.__directory_entries(parent)
            if entries is None:
                continue
            stem = posixpath.basename(self.__stem_key(dest)).casefold()
            for name in sorted(entries):
                name_stem, ext = posixpath.splitext(name)
                if ext.lower() not in media_ext or name_stem.casefold() != stem:
                    continue
                candidate = posixpath.join(parent, name)
                if self.__entry_state(candidate, anchor) == "present":
                    return candidate
        return None

    def __record_missing(self, row, target, anchor, group, known_stems):
        if not self.__eligible(row):
            return False
        # A cloud storage ID does not imply a readable local path.
        storage = getattr(row, "dest_storage", None)
        if (getattr(storage, "value", storage) or "local") != "local":
            return False
        dest = self.__local_path(row.dest)
        if not dest or not self.__path_matches_scope(dest, target, "series" if group else "movie", None):
            return False
        media_ext = self.__media_extensions()
        if posixpath.splitext(dest)[1].lower() not in media_ext:
            return False
        if self.__entry_state(dest, anchor) != "missing":
            return False
        parent = posixpath.dirname(dest)
        parent_state = self.__entry_state(parent, anchor)
        if parent_state == "missing":
            # The whole subdirectory is gone from the verified parent; no
            # same-stem STRM counterpart can remain there in the current view.
            return self.__entry_state(dest, anchor) == "missing"
        if parent_state != "directory":
            return False
        entries = self.__directory_entries(parent)
        if entries is None:
            return False
        stem = posixpath.basename(self.__stem_key(dest)).casefold()
        for name in entries:
            name_stem, ext = posixpath.splitext(name)
            if ext.lower() not in media_ext:
                continue
            # Same full filename stem with a surviving STRM or other media
            # extension may represent this record; never guess from resolution.
            if name_stem.casefold() == stem:
                return False
            # A group event contains no individual file paths. If the actual
            # files do not correspond to our history names, a renamed STRM or
            # unmapped library is possible. Keep missing histories here.
            if group and posixpath.join(parent, name_stem).casefold() not in known_stems:
                logger.warning(f"目录 {parent} 存在未对应整理记录的媒体 {name}，跳过不明确的记录")
                return False
        # Check the exact target one more time after enumerating counterparts.
        return self.__entry_state(dest, anchor) == "missing"

    def __get_transfer_his(self, media_type: str, media_name: str, media_path: str,
                           tmdb_id: int, season_num: str, episode_num: str):
        kind = str(getattr(media_type, "value", media_type)).strip().lower()
        if kind not in {"movie", "mov", "series", "tv", "tvshow", "season", "episode"}:
            logger.warning(f"Unsupported deletion media type {media_type}; skipped")
            return "", []
        try:
            season = self.__number(season_num)
            episode = self.__number(episode_num)
        except ValueError:
            logger.warning(f"{media_name}: invalid season or episode; skipped")
            return "", []
        if ((kind == "season" and (season is None or episode is not None)) or
                (kind == "episode" and (season is None or episode is None)) or
                (episode is not None and season is None) or
                (kind == "series" and (season is not None or episode is not None)) or
                (kind in {"movie", "mov"} and (season is not None or episode is not None))):
            logger.warning(f"{media_name}: incomplete or inconsistent deletion scope; skipped")
            return "", []
        if not self.__usable_target(media_path):
            logger.warning(f"{media_name} 删除路径无效，跳过")
            return "", []
        identity = str(tmdb_id or "").strip()
        valid_id = identity.isascii() and identity.isdigit() and int(identity) > 0
        if valid_id:
            identity = str(int(identity))
        if kind in {"movie", "mov"}:
            msg = f"\u7535\u5f71 {media_name} {identity}"
            if not valid_id:
                return msg, []
            # Read candidates by identity; confirm the selected version by path.
            rows = self._transferhis.get_by(media_source=MediaSource.TMDB,
                                            media_id=identity, mtype=MediaType.MOVIE.value,
                                            match_all_versions=True)
            return msg, self.__select_version(rows or [], media_path)
        msg = f"\u5267\u96c6 {media_name} {identity}"
        if season is not None:
            msg += f" S{season}"
        if episode is not None:
            msg += f"E{episode}"
        if not valid_id:
            # Legacy Emby season notifications can lack a series TMDB ID.
            # The V3 prefix query is followed by a literal directory-boundary check.
            root = self.__normalized_path(media_path)
            if kind != "season" or not self.__usable_target(root):
                return msg, []
            rows = self._transferhis.get_by(mtype=MediaType.TV.value, season=f"S{season}", dest=root) or []
            rows = self.__select_directory(rows, root)
            keys = {(str(getattr(r.media_source, "value", r.media_source)), str(r.media_id)) for r in rows}
            if len(keys) != 1:
                return msg, []
            source, identity = next(iter(keys))
            if source != MediaSource.TMDB.value or not identity.isascii() or not identity.isdigit() or int(identity) <= 0:
                return msg, []
            return msg, rows
        kwargs = dict(media_source=MediaSource.TMDB, media_id=identity, mtype=MediaType.TV.value)
        if season is not None:
            kwargs["season"] = f"S{season}"
        rows = self._transferhis.get_by(**kwargs) or []
        if episode is not None:
            # V3's episode query requires an exact path. Query the season first,
            # then filter episode and full version path (STRM extension allowed).
            rows = [r for r in rows if r.episodes == f"E{episode}"]
            rows = self.__select_version(rows, media_path)
        else:
            # Series/season IDs identify a work, not a version or library.
            # Restrict candidates to literal descendants of the deleted directory.
            rows = self.__select_directory(rows, media_path)
        return msg, rows

    def handle_torrent(self, type: str, src: str, torrent_hash: str):
        """
        判断种子是否局部删除
        局部删除则暂停种子
        全部删除则删除种子
        """
        download_id = torrent_hash
        download = self._default_downloader
        history_key = "%s-%s" % (download, torrent_hash)
        plugin_id = "TorrentTransfer"
        transfer_history = self.get_data(key=history_key,
                                         plugin_id=plugin_id)
        logger.info(f"查询到 {history_key} 转种历史 {transfer_history}")

        handle_torrent_hashs = []
        try:
            # 删除本次种子记录
            self._downloadhis.delete_file_by_fullpath(fullpath=src)

            # 根据种子hash查询所有下载器文件记录
            download_files = self._downloadhis.get_files_by_hash(download_hash=torrent_hash)
            if not download_files:
                logger.error(
                    f"未查询到种子任务 {torrent_hash} 存在文件记录，未执行下载器文件同步或该种子已被删除")
                return False, False, 0

            # 查询未删除数
            no_del_cnt = 0
            for download_file in download_files:
                if download_file and download_file.state and int(download_file.state) == 1:
                    no_del_cnt += 1

            if no_del_cnt > 0:
                logger.info(
                    f"查询种子任务 {torrent_hash} 存在 {no_del_cnt} 个未删除文件，执行暂停种子操作")
                delete_flag = False
            else:
                logger.info(
                    f"查询种子任务 {torrent_hash} 文件已全部删除，执行删除种子操作")
                delete_flag = True

            # 如果有转种记录，则删除转种后的下载任务
            if transfer_history and isinstance(transfer_history, dict):
                download = transfer_history['to_download']
                download_id = transfer_history['to_download_id']
                delete_source = transfer_history['delete_source']

                # 删除种子
                if delete_flag:
                    # 删除转种记录
                    self.del_data(key=history_key, plugin_id=plugin_id)

                    # 转种后未删除源种时，同步删除源种
                    if not delete_source:
                        logger.info(f"{history_key} 转种时未删除源下载任务，开始删除源下载任务…")

                        # 删除源种子
                        logger.info(f"删除源下载器下载任务：{self._default_downloader} - {torrent_hash}")
                        self.chain.remove_torrents(torrent_hash)
                        handle_torrent_hashs.append(torrent_hash)

                    # 删除转种后任务
                    logger.info(f"删除转种后下载任务：{download} - {download_id}")
                    # 删除转种后下载任务
                    self.chain.remove_torrents(hashs=download_id,
                                               downloader=download)
                    handle_torrent_hashs.append(download_id)
                else:
                    # 暂停种子
                    # 转种后未删除源种时，同步暂停源种
                    if not delete_source:
                        logger.info(f"{history_key} 转种时未删除源下载任务，开始暂停源下载任务…")

                        # 暂停源种子
                        logger.info(f"暂停源下载器下载任务：{self._default_downloader} - {torrent_hash}")
                        self.chain.stop_torrents(torrent_hash)
                        handle_torrent_hashs.append(torrent_hash)

                    logger.info(f"暂停转种后下载任务：{download} - {download_id}")
                    # 删除转种后下载任务
                    self.chain.stop_torrents(hashs=download_id, downloader=download)
                    handle_torrent_hashs.append(download_id)
            else:
                # 未转种de情况
                if delete_flag:
                    # 删除源种子
                    logger.info(f"删除源下载器下载任务：{download} - {download_id}")
                    self.chain.remove_torrents(download_id)
                else:
                    # 暂停源种子
                    logger.info(f"暂停源下载器下载任务：{download} - {download_id}")
                    self.chain.stop_torrents(download_id)
                handle_torrent_hashs.append(download_id)

            # 处理辅种
            handle_torrent_hashs = self.__del_seed(download_id=download_id,
                                                   delete_flag=delete_flag,
                                                   handle_torrent_hashs=handle_torrent_hashs)
            # 处理合集
            if str(type) == "电视剧":
                handle_torrent_hashs = self.__del_collection(src=src,
                                                             delete_flag=delete_flag,
                                                             torrent_hash=torrent_hash,
                                                             download_files=download_files,
                                                             handle_torrent_hashs=handle_torrent_hashs)
            return delete_flag, True, handle_torrent_hashs
        except Exception as e:
            logger.error(f"删种失败： {str(e)}")
            return False, False, 0

    def __del_collection(self, src: str, delete_flag: bool, torrent_hash: str, download_files: list,
                         handle_torrent_hashs: list):
        """
        处理合集
        """
        try:
            src_download_files = self._downloadhis.get_files_by_fullpath(fullpath=src)
            if src_download_files:
                for download_file in src_download_files:
                    # src查询记录 判断download_hash是否不一致
                    if download_file and download_file.download_hash and str(download_file.download_hash) != str(
                            torrent_hash):
                        # 查询新download_hash对应files数量
                        hash_download_files = self._downloadhis.get_files_by_hash(
                            download_hash=download_file.download_hash)
                        # 新download_hash对应files数量 > 删种download_hash对应files数量 = 合集种子
                        if hash_download_files \
                                and len(hash_download_files) > len(download_files) \
                                and hash_download_files[0].id > download_files[-1].id:
                            # 查询未删除数
                            no_del_cnt = 0
                            for hash_download_file in hash_download_files:
                                if hash_download_file and hash_download_file.state and int(
                                        hash_download_file.state) == 1:
                                    no_del_cnt += 1
                            if no_del_cnt > 0:
                                logger.info(f"合集种子 {download_file.download_hash} 文件未完全删除，执行暂停种子操作")
                                delete_flag = False

                            # 删除合集种子
                            if delete_flag:
                                self.chain.remove_torrents(hashs=download_file.download_hash,
                                                           downloader=download_file.downloader)
                                logger.info(f"删除合集种子 {download_file.downloader} {download_file.download_hash}")
                            else:
                                # 暂停合集种子
                                self.chain.stop_torrents(hashs=download_file.download_hash,
                                                         downloader=download_file.downloader)
                                logger.info(f"暂停合集种子 {download_file.downloader} {download_file.download_hash}")
                            # 已处理种子+1
                            handle_torrent_hashs.append(download_file.download_hash)

                            # 处理合集辅种
                            handle_torrent_hashs = self.__del_seed(download_id=download_file.download_hash,
                                                                   delete_flag=delete_flag,
                                                                   handle_torrent_hashs=handle_torrent_hashs)
        except Exception as e:
            logger.error(f"处理 {torrent_hash} 合集失败")
            print(str(e))

        return handle_torrent_hashs

    def __del_seed(self, download_id, delete_flag, handle_torrent_hashs):
        """
        删除辅种
        """
        # 查询是否有辅种记录
        history_key = download_id
        plugin_id = "IYUUAutoSeed"
        seed_history = self.get_data(key=history_key,
                                     plugin_id=plugin_id) or []
        logger.info(f"查询到 {history_key} 辅种历史 {seed_history}")

        # 有辅种记录则处理辅种
        if seed_history and isinstance(seed_history, list):
            for history in seed_history:
                downloader = history.get("downloader")
                torrents = history.get("torrents")
                if not downloader or not torrents:
                    return
                if not isinstance(torrents, list):
                    torrents = [torrents]

                # 删除辅种历史
                for torrent in torrents:
                    handle_torrent_hashs.append(torrent)
                    # 删除辅种
                    if delete_flag:
                        logger.info(f"删除辅种：{downloader} - {torrent}")
                        self.chain.remove_torrents(hashs=torrent,
                                                   downloader=downloader)
                    # 暂停辅种
                    else:
                        self.chain.stop_torrents(hashs=torrent, downloader=downloader)
                        logger.info(f"辅种：{downloader} - {torrent} 暂停")

                    # 处理辅种的辅种
                    handle_torrent_hashs = self.__del_seed(download_id=torrent,
                                                           delete_flag=delete_flag,
                                                           handle_torrent_hashs=handle_torrent_hashs)

            # 删除辅种历史
            if delete_flag:
                self.del_data(key=history_key,
                              plugin_id=plugin_id)
        return handle_torrent_hashs

    def get_state(self) -> bool:
        """
        获取插件启用状态
        """
        return bool(self._enabled)

    def stop_service(self):
        """
        退出插件，清理定时任务
        """
        try:
            if self._scheduler:
                self._scheduler.remove_all_jobs()
                if self._scheduler.running:
                    self._scheduler.shutdown()
                self._scheduler = None
        except Exception as e:
            logger.error("退出插件失败：%s" % str(e))

    @eventmanager.register(EventType.DownloadFileDeleted)
    def downloadfile_del_sync(self, event: Event):
        """
        下载文件删除处理事件
        """
        if not self._enabled or not self._del_source or not event:
            return
        event_data = event.event_data or {}
        src = event_data.get("src")
        if not src:
            return
        # 查询下载hash
        download_hash = self._downloadhis.get_hash_by_fullpath(src)
        if download_hash:
            download_history = self._downloadhis.get_by_hash(download_hash)
            if download_history:
                self.handle_torrent(type=download_history.type, src=src, torrent_hash=download_hash)
        else:
            logger.warn(f"未查询到文件 {src} 对应的下载记录")

    @staticmethod
    def get_tmdbimage_url(path: str, prefix="w500"):
        if not path:
            return ""
        tmdb_image_url = f"https://{settings.TMDB_IMAGE_DOMAIN}"
        return tmdb_image_url + f"/t/p/{prefix}{path}"

    @staticmethod
    def format_timestamp(json_data: dict) -> str:
        from app.sdk.utilities import StringUtils

        return StringUtils.format_timestamp(
            StringUtils.str_to_timestamp(
                json_data.get("UtcTimestamp")  # jellyfin
                or json_data.get("Date")  # emby
            )
        )
