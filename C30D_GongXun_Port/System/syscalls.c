#include <sys/types.h>

int _close(int File)
{
	(void)File;
	return -1;
}

off_t _lseek(int File,off_t Offset,int Direction)
{
	(void)File;
	(void)Offset;
	(void)Direction;
	return 0;
}

int _read(int File,char *Buffer,int Length)
{
	(void)File;
	(void)Buffer;
	(void)Length;
	return 0;
}

int _write(int File,char *Buffer,int Length)
{
	(void)File;
	(void)Buffer;
	return Length;
}
